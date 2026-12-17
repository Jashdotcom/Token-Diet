from contextlib import contextmanager
from pathlib import Path

from docx import Document
from pypdf import PdfReader


@contextmanager
def _open_binary(source):
    if hasattr(source, "read"):
        seek = getattr(source, "seek", None)
        if callable(seek):
            seek(0)
        yield source
        return

    with open(source, "rb") as file:
        yield file


def extract_text(source, name=None):
    file_name = name if name is not None else getattr(source, "name", source)
    extension = Path(str(file_name)).suffix.lower()

    if extension == ".pdf":
        return extract_pdf(source)

    if extension == ".txt":
        return extract_txt(source)

    if extension == ".docx":
        return extract_docx(source)

    raise ValueError(f"Unsupported file type: {extension}")


def extract_pdf(source):
    with _open_binary(source) as file:
        reader = PdfReader(file)

        pages = []

        for page in reader.pages:
            text = page.extract_text()

            if text:
                pages.append(text)

        return "\n".join(pages)


def extract_txt(source):
    with _open_binary(source) as file:
        content = file.read()

    if isinstance(content, bytes):
        content = content.decode("utf-8")

    return content.replace("\r\n", "\n").replace("\r", "\n")


def extract_docx(source):
    with _open_binary(source) as file:
        document = Document(file)

        paragraphs = [
            paragraph.text
            for paragraph in document.paragraphs
            if paragraph.text.strip()
        ]

        return "\n".join(paragraphs)
