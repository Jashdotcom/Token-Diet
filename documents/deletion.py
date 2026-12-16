import logging
import shutil
import tempfile

from django.core.files import File
from django.db import transaction

from .models import Document


logger = logging.getLogger(__name__)


class DocumentDeletionError(Exception):
    pass


def _restore_file(storage, file_name, backup):
    if not backup or storage.exists(file_name):
        return
    backup.seek(0)
    restored_name = storage.save(file_name, File(backup))
    if restored_name != file_name:
        try:
            storage.delete(restored_name)
        except Exception:
            logger.exception("Could not remove a partial document-file restoration.")
        raise OSError("Storage restored the document under a different name.")


def delete_document(document_id):
    storage = None
    file_name = ""
    backup = None
    try:
        with transaction.atomic():
            document = Document.objects.select_for_update().get(pk=document_id)
            storage = document.file.storage
            file_name = document.file.name
            if file_name and storage.exists(file_name):
                backup = tempfile.TemporaryFile(mode="w+b")
                with storage.open(file_name, "rb") as source:
                    shutil.copyfileobj(source, backup)
                backup.flush()
                storage.delete(file_name)
                if storage.exists(file_name):
                    raise OSError("Storage did not remove the uploaded document.")
            document.delete()
    except Document.DoesNotExist:
        raise
    except Exception as error:
        if backup and storage and file_name:
            try:
                _restore_file(storage, file_name, backup)
            except Exception as restore_error:
                logger.exception(
                    "Could not restore the file for document %s after deletion failed.",
                    document_id,
                )
                raise DocumentDeletionError(
                    "Document deletion failed and its file could not be restored. "
                    "Contact an administrator."
                ) from restore_error
        logger.exception("Could not safely delete document %s.", document_id)
        raise DocumentDeletionError(
            "The document could not be safely deleted. Please try again."
        ) from error
    finally:
        if backup:
            backup.close()
