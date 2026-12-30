from .base import *  # noqa: F401,F403
from .base import env

DEBUG = True
SECRET_KEY = env("SECRET_KEY", "development-only-key-do-not-use-on-a-live-site")
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
TRUST_PROXY_IP = False
