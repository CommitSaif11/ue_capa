"""
fine_tune_cpu.py
CPU-based fine-tuning script for PRISM project
"""

from transformers import AutoModelForCausalLM, AutoTokenizer, TrainingArguments
from peft import LoraConfig, get_peft_model
from trl import SFTTrainer
from datasets import load_dataset
import torch

print("Loading model for CPU fine-tuning...")

model_name = "Qwen/Qwen2.5-3B-Instruct"   # Smaller model for CPU

model = AutoModelForCausalLM.from_pretrained(
    model_name,
    torch_dtype=torch.float32,
    device_map="cpu",
    trust_remote_code=True
)

tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
tokenizer.pad_token = tokenizer.eos_token

# LoRA Configuration
peft_config = LoraConfig(
    r=16,
    lora_alpha=16,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    lora_dropout=0.05,
    bias="none",
    task_type="CAUSAL_LM"
)

model = get_peft_model(model, peft_config)

# Load dataset
dataset = load_dataset("json", data_files="train.jsonl", split="train")

trainer = SFTTrainer(
    model=model,
    tokenizer=tokenizer,
    train_dataset=dataset,
    dataset_text_field="messages",
    max_seq_length=2048,
    args=TrainingArguments(
        output_dir="output_cpu",
        per_device_train_batch_size=1,
        gradient_accumulation_steps=4,
        max_steps=60,                    # Adjust based on your needs
        learning_rate=2e-4,
        logging_steps=5,
        save_steps=30,
        optim="adamw_torch",
        weight_decay=0.01,
        lr_scheduler_type="linear",
        seed=42,
        report_to="none",
    ),
)

print("Starting CPU fine-tuning... This will take time.")
trainer.train()

# Save the model
model.save_pretrained("output_cpu/final_model")
tokenizer.save_pretrained("output_cpu/final_model")

print("Fine-tuning completed!")
print("Model saved in: output_cpu/final_model")