import logging
from typing import Dict, Any, List, Generator
import threading
from transformers import AutoModelForCausalLM, AutoTokenizer, TextIteratorStreamer

logger = logging.getLogger(__name__)

# Map UI model IDs to actual open-weight HuggingFace repo IDs
MODEL_MAP = {
    "model-1": "unsloth/gemma-3-270m-it",
    "model-2": "HuggingFaceTB/SmolLM2-1.7B-Instruct",
    "model-3": "TinyLlama/TinyLlama-1.1B-Chat-v1.0"
}

class InferenceEngine:
    """
    Real inference logic using HuggingFace Transformers.
    """
    def __init__(self, model_id: str, device: str):
        self.model_id = model_id
        self.hf_model_id = MODEL_MAP.get(self.model_id, MODEL_MAP["model-1"])
        self.device = device
        self._model = None
        self._tokenizer = None

    def load(self):
        logger.info(f"Loading tokenizer for {self.hf_model_id}")
        self._tokenizer = AutoTokenizer.from_pretrained(self.hf_model_id)
        
        logger.info(f"Loading model {self.hf_model_id} on {self.device}")
        self._model = AutoModelForCausalLM.from_pretrained(
            self.hf_model_id,
            device_map=self.device
        )
        logger.info(f"Model {self.hf_model_id} loaded successfully.")

    def generate(self, prompt: str, max_tokens: int = 150) -> Generator[str, None, None]:
        if not self._model or not self._tokenizer:
            raise RuntimeError("Model is not loaded.")
        
        logger.debug(f"Executing inference for prompt: {prompt[:30]}...")
        
        # Tokenize input using chat template
        messages = [{"role": "user", "content": prompt}]
        formatted_prompt = self._tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self._tokenizer(formatted_prompt, return_tensors="pt").to(self.device)
        
        # Setup streamer
        streamer = TextIteratorStreamer(self._tokenizer, skip_prompt=True, skip_special_tokens=True)
        
        generation_kwargs = dict(
            **inputs,
            streamer=streamer,
            max_new_tokens=max_tokens,
            pad_token_id=self._tokenizer.eos_token_id,
            do_sample=True,
            temperature=0.7,
        )
        
        # Run generation in a background thread so we can yield chunks as they stream
        thread = threading.Thread(target=self._model.generate, kwargs=generation_kwargs)
        thread.start()
        
        # Yield tokens to the gRPC stream
        for new_text in streamer:
            if new_text:
                yield new_text
