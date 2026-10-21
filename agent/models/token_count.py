"""Local chat-template token counting; never download files during a solve."""

import hashlib
from pathlib import Path


class LocalTokenCounter:
    """Count the configured model's rendered chat, without loading weights."""

    def __init__(self, directory, *, model_name: str, template_kwargs: dict):
        directory = Path(directory).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Tokenizer path must be a local directory")
        # A complete fast tokenizer is required: do not resolve a hub model ID.
        files = [directory / "tokenizer.json", directory / "tokenizer_config.json"]
        template_file = directory / "chat_template.jinja"
        if template_file.is_file():
            files.append(template_file)
        hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        from transformers import AutoTokenizer

        self._tokenizer = AutoTokenizer.from_pretrained(
            str(directory), local_files_only=True, trust_remote_code=False)
        if not self._tokenizer.chat_template:
            raise ValueError("Tokenizer must provide the serving model's chat template")
        self._kwargs = dict(template_kwargs)
        if set(self._kwargs) & {"tokenize", "add_generation_prompt", "return_dict",
                                "truncation", "max_length", "messages"}:
            raise ValueError("Chat settings cannot override token-counting controls")
        self.metadata = {
            "method": "local_chat_template", "model": model_name,
            "files_sha256": hashes, "template_kwargs": dict(self._kwargs),
            "chat_template_sha256": hashlib.sha256(
                self._tokenizer.get_chat_template().encode("utf-8")).hexdigest(),
            "safety_margin_tokens": 128,
        }

    def count(self, messages: list[dict[str, str]]) -> int:
        ids = self._tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True,
            return_dict=False, truncation=False, **self._kwargs)
        return len(ids)

    def count_text(self, text: str) -> int:
        """Count candidate code without chat-template or special-token overhead."""
        return len(self._tokenizer.encode(text, add_special_tokens=False))


def configured_token_counter(model, settings, *, root):
    """Load the Agent's declared local assets at its composition boundary."""
    if settings is None:
        return None
    if model.name not in settings['models']:
        raise ValueError("Configured tokenizer does not match the selected model")
    directory = (Path(root) / settings['path']).resolve(strict=True)
    kwargs = dict(model.chat_template_kwargs)
    if model.enable_thinking is not None:
        kwargs["enable_thinking"] = model.enable_thinking
    if model.reasoning_effort is not None:
        kwargs["reasoning_effort"] = model.reasoning_effort
    return LocalTokenCounter(directory, model_name=model.name, template_kwargs=kwargs)
