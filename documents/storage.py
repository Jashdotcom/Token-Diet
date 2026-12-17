import shutil
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import File
from django.core.files.storage import Storage
from django.utils.deconstruct import deconstructible


def _get_cloudinary_modules():
    try:
        import cloudinary
        import cloudinary.api
        import cloudinary.exceptions
        import cloudinary.uploader
        import cloudinary.utils
    except ImportError as error:
        raise ImproperlyConfigured(
            "Install the cloudinary package to use CloudinaryRawStorage."
        ) from error

    return (
        cloudinary.api,
        cloudinary.exceptions,
        cloudinary.uploader,
        cloudinary.utils,
    )


@deconstructible
class CloudinaryRawStorage(Storage):
    resource_type = "raw"
    delivery_type = "authenticated"
    download_timeout = 30
    spool_max_size = 8 * 1024 * 1024
    signed_url_ttl = 300

    def get_available_name(self, name, max_length=None):
        name = super().get_available_name(name, max_length=max_length)
        return name.replace("\\", "/")

    @staticmethod
    def _normalize_name(name):
        return str(name).replace("\\", "/")

    def _download_url(self, name):
        _, _, _, cloudinary_utils = _get_cloudinary_modules()
        return cloudinary_utils.private_download_url(
            name,
            None,
            resource_type=self.resource_type,
            type=self.delivery_type,
            expires_at=int(time.time()) + self.signed_url_ttl,
            attachment=True,
            secure=True,
        )

    def _open(self, name, mode="rb"):
        if mode != "rb":
            raise ValueError("CloudinaryRawStorage supports binary read mode only.")

        name = self._normalize_name(name)
        url = self._download_url(name)

        temporary_file = tempfile.SpooledTemporaryFile(
            max_size=self.spool_max_size,
            mode="w+b",
        )
        complete = False
        try:
            try:
                with urlopen(url, timeout=self.download_timeout) as response:
                    shutil.copyfileobj(response, temporary_file)
            except HTTPError as error:
                if error.code == 404:
                    raise FileNotFoundError(name) from error
                raise

            temporary_file.seek(0)
            stored_file = File(temporary_file, name=name)
            complete = True
            return stored_file
        finally:
            if not complete:
                temporary_file.close()

    def _save(self, name, content):
        _, _, uploader, _ = _get_cloudinary_modules()
        name = self._normalize_name(name)

        if hasattr(content, "seek"):
            content.seek(0)

        result = uploader.upload(
            content,
            public_id=name,
            resource_type=self.resource_type,
            type=self.delivery_type,
            overwrite=False,
            use_filename=False,
            unique_filename=False,
        )
        if result.get("existing") is True:
            raise FileExistsError(
                f"Cloudinary retained an existing asset for {name!r}."
            )
        saved_name = result.get("public_id")
        if saved_name != name:
            raise OSError(
                f"Cloudinary returned public_id {saved_name!r} for {name!r}."
            )
        return saved_name

    def exists(self, name):
        api, exceptions, _, _ = _get_cloudinary_modules()
        name = self._normalize_name(name)
        try:
            api.resource(
                name,
                resource_type=self.resource_type,
                type=self.delivery_type,
            )
        except exceptions.NotFound:
            return False
        return True

    def delete(self, name):
        _, exceptions, uploader, _ = _get_cloudinary_modules()
        name = self._normalize_name(name)
        try:
            result = uploader.destroy(
                name,
                resource_type=self.resource_type,
                type=self.delivery_type,
                invalidate=True,
            )
        except exceptions.NotFound:
            return

        status = result.get("result")
        if status not in {"ok", "not found"}:
            raise OSError(
                f"Cloudinary could not delete {name!r}: {status!r}."
            )

    def size(self, name):
        api, exceptions, _, _ = _get_cloudinary_modules()
        name = self._normalize_name(name)
        try:
            result = api.resource(
                name,
                resource_type=self.resource_type,
                type=self.delivery_type,
            )
        except exceptions.NotFound as error:
            raise FileNotFoundError(name) from error
        return int(result["bytes"])

    def url(self, name):
        return self._download_url(self._normalize_name(name))
