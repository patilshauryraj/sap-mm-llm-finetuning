# adapter/

The LoRA adapter produced by `notebooks/train_and_evaluate_colab.ipynb` goes here
(`adapter_config.json`, `adapter_model.safetensors`, tokenizer files).

**Status: Populated** from the Google Colab Tesla T4 run (`Qwen/Qwen2.5-1.5B-Instruct`, 4-bit NF4 QLoRA, r=16, alpha=32, 8 epochs, 18.46M trainable parameters).
This folder holds the LoRA adapter weights (`adapter_model.safetensors`, ~70.5 MB) and tokenizer files; the base model is downloaded from Hugging Face at load time.
