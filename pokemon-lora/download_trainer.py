"""按固定提交与 SHA256 下载 Diffusers 上游脚本，仅保存文件。"""
from common import DIFFUSERS_COMMIT, ROOT, download
from train import OFFICIAL_SHA256


if __name__ == "__main__":
    name = "train_text_to_image_lora.py"
    url = f"https://raw.githubusercontent.com/huggingface/diffusers/{DIFFUSERS_COMMIT}/examples/text_to_image/{name}"
    print(download(url, ROOT / "vendor" / name, OFFICIAL_SHA256))
