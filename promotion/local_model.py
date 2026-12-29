from pathlib import Path

from .model import LOCAL_REPLY_LIMIT, Model


class LocalModel(Model):
    """Run an already-downloaded instruction model and count its actual token IDs."""

    # The local model sometimes translates longer batch instructions into
    # separate bilingual records. All returned keys and amounts are still checked.
    numbered_price_instruction = "请逐字复制以下 JSON 对象，不改变键和值。只输出原始 JSON，不要解释，不要翻译。"
    # Historical prompt for replay. New interactive sessions also require the
    # named fields so an array cannot silently drop the verdict.
    single_margin_instruction = numbered_price_instruction
    session_margin_instruction = numbered_price_instruction.removesuffix("。") + "，不要转为数组。"

    def __init__(self, path):
        directory = Path(path)
        if not (directory / "config.json").is_file():
            raise ValueError(f"本地模型缺少 config.json：{directory}")
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise ValueError("本地模型需要安装 torch 和 transformers。") from exc
        super().__init__(name=directory.name)
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        if self.device == "cpu":
            torch.set_num_threads(min(4, torch.get_num_threads()))
        dtype = torch.float16 if self.device == "cuda" else torch.float32
        self.tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
        self.generator = AutoModelForCausalLM.from_pretrained(
            directory, local_files_only=True, use_safetensors=True, dtype=dtype,
        ).to(self.device).eval()

    @property
    def mode(self):
        return "local-llm"

    def request(self, payload):
        inputs = self.tokenizer.apply_chat_template(
            payload["messages"], tokenize=True, add_generation_prompt=True,
            return_dict=True, return_tensors="pt",
        ).to(self.device)
        input_count = inputs["input_ids"].shape[-1]
        limit = payload.get("max_tokens", LOCAL_REPLY_LIMIT)
        with self.torch.inference_mode():
            output = self.generator.generate(
                **inputs, do_sample=False, max_new_tokens=limit,
                temperature=None, top_p=None, top_k=None,
            )
        generated = output[0, input_count:]
        eos = self.generator.generation_config.eos_token_id
        stops = eos if isinstance(eos, (list, tuple)) else (eos,)
        truncated = generated.numel() >= limit and generated[-1].item() not in stops
        return {
            "choices": [{"message": {"content": self.tokenizer.decode(generated, skip_special_tokens=True)},
                         "finish_reason": "length" if truncated else "stop"}],
            "usage": {"prompt_tokens": input_count, "completion_tokens": generated.numel()},
        }
