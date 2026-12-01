"""全局配置：全部可通过环境变量覆盖，默认值保证开箱即用。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "kb.sqlite3"
WEB_DIR = BASE_DIR / "web"
SAMPLES_DIR = BASE_DIR / "samples"

# 服务
HOST = os.getenv("KB_HOST", "0.0.0.0")
PORT = int(os.getenv("KB_PORT", "8848"))

# 切片
CHUNK_SIZE = int(os.getenv("KB_CHUNK_SIZE", "420"))
CHUNK_OVERLAP = int(os.getenv("KB_CHUNK_OVERLAP", "80"))

# 检索
TOP_K = int(os.getenv("KB_TOP_K", "5"))
RRF_K = 60
BM25_K1 = 1.5
BM25_B = 0.75

# 大模型（可选）：OpenAI 兼容接口，留空则使用本地抽取式生成
LLM_API_KEY = os.getenv("KB_LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("KB_LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_MODEL = os.getenv("KB_LLM_MODEL", "deepseek-chat")
LLM_TIMEOUT = int(os.getenv("KB_LLM_TIMEOUT", "60"))

DATA_DIR.mkdir(parents=True, exist_ok=True)
