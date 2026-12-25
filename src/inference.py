"""Model loading and greedy generation helper for evaluate.py --generate and demo.py.

torch, transformers, and peft are imported lazily inside the functions so data
prep, scoring, and pytest run on a CPU laptop without installing the GPU stack.
"""
from __future__ import annotations

import time
from pathlib import Path


def load_model(cfg: dict, adapter_dir: str | Path | None = None):
    """Load the base model (4-bit on CUDA), optionally with the LoRA adapter on top."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    name = cfg["model"]["name"]
    tokenizer = AutoTokenizer.from_pretrained(name, padding_side="left")
    kwargs: dict = {}
    if torch.cuda.is_available():
        q = cfg["quantization"]
        if q["load_in_4bit"]:
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type=q["bnb_4bit_quant_type"],
                bnb_4bit_use_double_quant=q["bnb_4bit_use_double_quant"],
                bnb_4bit_compute_dtype=getattr(torch, q["bnb_4bit_compute_dtype"]),
            )
        else:
            kwargs["torch_dtype"] = torch.float16
        kwargs["device_map"] = {"": 0}
    else:  # CPU fallback: works for a demo, but expect a few tokens per second
        kwargs["torch_dtype"] = torch.float32

    model = AutoModelForCausalLM.from_pretrained(name, **kwargs)
    if adapter_dir is not None:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, str(adapter_dir))
    model.eval()
    return model, tokenizer


def generate(model, tokenizer, messages_batch: list[list[dict]], gen_cfg: dict) -> list[dict]:
    """Greedy-decode one reply per conversation. Returns raw text + token/time stats."""
    import torch

    results: list[dict] = []
    batch_size = gen_cfg.get("batch_size", 1)
    for start in range(0, len(messages_batch), batch_size):
        batch = messages_batch[start : start + batch_size]
        prompts = [tokenizer.apply_chat_template(m, tokenize=False, add_generation_prompt=True) for m in batch]
        inputs = tokenizer(prompts, return_tensors="pt", padding=True).to(model.device)
        began = time.time()
        with torch.no_grad():
            out = model.generate(
                **inputs,
                max_new_tokens=gen_cfg["max_new_tokens"],
                do_sample=gen_cfg["do_sample"],
                repetition_penalty=gen_cfg.get("repetition_penalty", 1.0),
                temperature=None, top_p=None, top_k=None,  # silence sampling-only warnings under greedy
                pad_token_id=tokenizer.pad_token_id,
            )
        elapsed = time.time() - began
        for row in out:
            new_ids = row[inputs["input_ids"].shape[1]:]
            n_tokens = int((new_ids != tokenizer.pad_token_id).sum())
            results.append({
                "raw_output": tokenizer.decode(new_ids, skip_special_tokens=True).strip(),
                "new_tokens": n_tokens,
                "batch_seconds": round(elapsed, 1),
            })
    return results
