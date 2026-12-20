"""`python -m app` ile sunucuyu .env ayarlarındaki adreste (varsayılan 127.0.0.1:8000) başlatır."""

import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.app_host, port=settings.app_port, reload=False)


if __name__ == "__main__":
    main()
