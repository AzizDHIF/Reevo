import logging
from typing import Optional
from .openai import OpenAIClient
import os
import yaml
logger = logging.getLogger(__name__)

class LlamaAPIClient(OpenAIClient):

    def __init__(
        self,
        model: str,
        temperature: float = 1.0,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> None:
      
       

        super().__init__(model, temperature, base_url, api_key)
        if self.api_key_path:
                with open(self.api_key_path, "r") as f:
                    api_key = yaml.safe_load(f)["api_0_groq"]
    def _switch_api_key(self):
        with self._api_key_lock:
            self.current_api_key_index += 1
            new_index = self.current_api_key_index % 5
            logging.info(f"Switching to API key index: {new_index}")
            new_key = yaml.safe_load(open(self.api_key_path, "r"))[f"api_{new_index}_groq"]
           
            self.client = self.ClientClass(api_key=new_key, base_url=self.base_url)
            return True
    def _chat_completion_api(self, messages: list[dict], temperature: float, n: int = 1):
        choices = []
        for _ in range(n):
            response = self.client.chat.completions.create(
                model=self.model, messages=messages, temperature=temperature, stream=False,
                max_tokens=1024, timeout=100,
            )
            choices.extend(response.choices)
        return choices
