import time
from typing import Optional
import time
import logging
import concurrent
from random import random
import os
import yaml 
import httpx
import openai
logger = logging.getLogger(__name__)

class BaseClient(object):
    MAX_ATTEMPTS = 30  # tentatives par appel (attente plafonnée à 60 s : ~25 min au pire)

    def __init__(
        self,
        model: str,
        temperature: float = 1.0,
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.current_api_key_index = 0  
        ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.api_key_path = os.path.join(ROOT_DIR, "api_key.yaml")  
   
        
    
    def _chat_completion_api(self, messages: list[dict], temperature: float, n: int = 1):
        raise NotImplemented
    

    def chat_completion(self, n: int, messages: list[dict], temperature: Optional[float] = None) -> list[dict]:
        """
        Generate n responses using OpenAI Chat Completions API
        """
        temperature = self.temperature if temperature is None else temperature
        time.sleep(random())

        response_cur = None
        for attempt in range(self.MAX_ATTEMPTS):
            try:
                response_cur = self._chat_completion_api(messages, temperature, n)
            except (openai.APIConnectionError, httpx.ConnectError, httpx.ReadError, httpx.ConnectTimeout) as e:
                # Erreur de connexion (tunnel SSH coupé, serveur local injoignable, etc.)
                wait_time = min(5 * (attempt + 1), 60)  # backoff progressif, plafonné à 60s
                logger.warning(
                    f"Connection error (attempt {attempt+1}): {e}. "
                    f"Vérifie que le tunnel SSH est actif. Nouvelle tentative dans {wait_time}s..."
                )
                time.sleep(wait_time)
            except Exception as e:
                logger.exception(e)
                logger.info(f"Attempt {attempt+1} failed with error: {e}")
                if "tokens per minute (tpm)" in str(e).lower() and "rate limit reached" in str(e).lower():
                    logging.info(" Minute Rate limit  detected. Waiting 60 seconds before retrying...")
                    time.sleep(65)
                if "on tokens per day (tpd)" in str(e).lower() and "rate limit reached" in str(e).lower():
                    logging.info(" Daily rate limit  detected. Changing API key")

                    if not self._switch_api_key():
                        # Aucune autre clé : réessayer ne servirait à rien avant le lendemain
                        raise RuntimeError("Daily token limit reached and this client has no other API key to switch to.") from e


                time.sleep(1)
            else:
                break
        if response_cur is None:
            raise RuntimeError(f"LLM call failed after {self.MAX_ATTEMPTS} attempts (see the errors logged above).")

        return response_cur

    def _switch_api_key(self) -> bool:
        """Passe à une autre clé API. Renvoie False si le client n'en a pas d'autre."""
        return False
    
    def multi_chat_completion(self, messages_list: list[list[dict]], n: int = 1, temperature: Optional[float] = None):
        """
        An example of messages_list:
        
        messages_list = [
            [
                {"role": "system", "content": "You are a helpful assistant."},
                {"role": "user", "content": "Hello!"},
            ],
            [
                {"role": "system", "content": "You are a knowledgeable guide."},
                {"role": "user", "content": "How are you?"},
            ],
            [
                {"role": "system", "content": "You are a witty comedian."},
                {"role": "user", "content": "Tell me a joke."},
            ]
        ]
        param: n: number of responses to generate for each message in messages_list
        """
        # If messages_list is not a list of list (i.e., only one conversation), convert it to a list of list
        assert isinstance(messages_list, list), "messages_list should be a list."
        if not isinstance(messages_list[0], list):
            messages_list = [messages_list]
        
        if len(messages_list) > 1:
            assert n == 1, "Currently, only n=1 is supported for multi-chat completion."
        
        if "gpt" not in self.model:
            # Transform messages if n > 1
            messages_list *= n
            n = 1

        with concurrent.futures.ThreadPoolExecutor() as executor:
            args = [dict(n=n, messages=messages, temperature=temperature) for messages in messages_list]
            choices = executor.map(lambda p: self.chat_completion(**p), args)

        contents: list[str] = []
        for choice in choices:
            for c in choice:
                contents.append(c.message.content)
        return contents