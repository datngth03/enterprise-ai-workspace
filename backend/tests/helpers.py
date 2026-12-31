import io
import zipfile

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.identity.models import User

JWT_SECRET = "test-secret-that-is-at-least-32-characters"
PASSWORD = "only-used-in-tests"
LAN, NAM = "lan@minh-an.example", "nam@minh-an.example"
ADMIN, VY = "admin@minh-an.example", "vy@hai-phong.example"

PDF = b"%PDF-1.7\nnot a complete PDF, but enough for the type check\n"


def make_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


DOCX = make_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w:document/>"})


def login(client: TestClient, email: str, password: str = PASSWORD) -> Response:
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def auth(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def get_user(session: Session, email: str) -> User:
    return session.scalars(select(User).where(User.email == email)).one()
