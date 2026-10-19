# Qwen3.8-27B tokenizer

Text tokenizer and chat template from
[Qwen/Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B/tree/main),
retrieved 2026-10-19. Upstream license is retained in `LICENSE`.
No model weights are included.

The Agent loads these files locally through its manifest. Each call records their
SHA-256 identities and effective thinking/template settings. Twenty archived
Qwen API requests matched the local input counts exactly; the GGUF deployment's
actual serving template still needs the same comparison during deployment checks.
