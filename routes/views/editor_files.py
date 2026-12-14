"""Keep upload metadata and binary data in the editor's transaction."""
import json
from io import BytesIO
from uuid import uuid4

from flask import request, send_file, url_for

from database import db
from models.lessons import AuthoringFile

LIMIT = 10 * 1024 * 1024
DOCUMENTS = {"pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "zip"}


def download(file_id):
    item = db.get_or_404(AuthoringFile, file_id)
    response = send_file(BytesIO(item.data), download_name=item.name,
                         mimetype=item.image_type or "application/octet-stream",
                         as_attachment=not item.image_type)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.cache_control.private = True
    return response


def _image_type(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("Use a PNG, JPEG, GIF or WebP featured image.")


def _store(upload, owner, image=False):
    name = upload.filename.replace("\\", "/").split("/")[-1]
    ext = name.rsplit(".", 1)[-1].lower()
    if len(name) > 255 or not name:
        raise ValueError("Use a filename of up to 255 characters.")
    if not image and ("." not in name or ext not in DOCUMENTS):
        raise ValueError("Use a PDF, Office document or ZIP attachment.")
    data = upload.stream.read(LIMIT + 1)
    if not data or len(data) > LIMIT:
        raise ValueError("Each upload must be nonempty and at most 10 MB.")
    item = AuthoringFile(id=uuid4().hex, name=name, data=data,
                         image_type=_image_type(data) if image else None, **owner)
    db.session.add(item)
    return dict(id=item.id, name=name, url=url_for("authoring_file", file_id=item.id),
                size_formatted=f"{len(data) / 1024:.1f} KB", extension=ext, type=ext.upper())


def apply_files(kind, record):
    owner = {kind + "_id": record.id}
    files = AuthoringFile.query.filter_by(**owner)
    image = request.files.get("featured_image")
    if image or request.form.get("remove_featured_image") == "1":
        files.filter(AuthoringFile.image_type.isnot(None)).delete()
        record.featured_image = _store(image, owner, image=True)["url"] if image else None
    removed = set(request.form.getlist("remove_attachments[]"))
    uploads = [f for f in request.files.getlist("attachment_files[]") if f]
    if removed or uploads:
        attachments = [a for a in record.get_attachments() if str(a.get("id")) not in removed]
        if removed:
            files.filter(AuthoringFile.image_type.is_(None), AuthoringFile.id.in_(removed)).delete()
        attachments.extend(_store(f, owner) for f in uploads)
        record.attachments = json.dumps(attachments) if attachments else None
