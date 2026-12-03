# Copyright (c) Meta Platforms, Inc. and affiliates.
# This software may be used and distributed according to the terms of the Llama 2 Community License Agreement.

# from accelerate import init_empty_weights, load_checkpoint_and_dispatch
import fire
import torch
import os
import sys
import warnings
from typing import List

from transformers import LlamaConfig, LlamaTokenizer, LlamaForCausalLM
from chat_api.Llama2_chat.model_utils import load_model
from chat_api.Llama2_chat.chat_utils import format_tokens
model_name =  "meta-llama/Llama-2-70b-chat-hf"
quantization = True
max_new_tokens =500 #The maximum numbers of tokens to generate
min_new_tokens=0 #The minimum numbers of tokens to generate
prompt_file=None
# seed=42, #seed value for reproducibility
safety_score_threshold=0.5
do_sample=True #Whether or not to use sampling ; use greedy decoding otherwise.
use_cache=True  #[optional] Whether or not the model should use the past last key/values attentions Whether or not the model should use the past last key/values attentions (if applicable to the model) to speed up decoding.
top_p=0.95 # [optional] If set to float < 1, only the smallest set of most probable tokens with probabilities that add up to top_p or higher are kept for generation.
temperature=0.9 # [optional] The value used to modulate the next token probabilities.
top_k=50 # [optional] The number of highest probability vocabulary tokens to keep for top-k-filtering.
repetition_penalty=1.2 #The parameter for repetition penalty. 1.0 means no penalty.
length_penalty=1 #[optional] Exponential penalty to the length that is used with beam-based generation.
enable_azure_content_safety=False # Enable safety check with Azure content safety api
enable_sensitive_topics=False # Enable check for sensitive topics using AuditNLG APIs
enable_saleforce_content_safety=True # Enable safety check woth Saleforce safety flan t5



# Set the seeds for reproducibility
torch.cuda.manual_seed(42)
torch.manual_seed(42)
model = load_model(model_name, quantization)
tokenizer = LlamaTokenizer.from_pretrained(model_name)
tokenizer.add_special_tokens(
    {

        "pad_token": "<PAD>",
    }
)


def get_message(mess_list):
    # if prompt_file is not None:
    #     assert os.path.exists(
    #         prompt_file
    #     ), f"Provided Prompt file does not exist {prompt_file}"
    #
    #     dialogs= read_dialogs_from_file(prompt_file)
    #
    # elif not sys.stdin.isatty():
    #     dialogs = "\n".join(sys.stdin.readlines())
    # else:
    #     print("No user prompt provided. Exiting.")
    #     sys.exit(1)
    #
    # print(f"User dialogs:\n{dialogs}")
    # print("\n==================================\n")
    dialogs = [mess_list]
    chats = format_tokens(dialogs, tokenizer)

    with torch.no_grad():
        for idx, chat in enumerate(chats):
            # print(f"User prompt deemed safe.")
            # print("User prompt:\n", dialogs[idx][0]["content"])
            # print("\n==================================\n")
            tokens= torch.tensor(chat).long()
            tokens= tokens.unsqueeze(0)
            tokens= tokens.to("cuda:0")
            outputs = model.generate(
                tokens,
                max_new_tokens=max_new_tokens,
                do_sample=do_sample,
                top_p=top_p,
                temperature=temperature,
                use_cache=use_cache,
                # top_k=top_k,
                repetition_penalty=repetition_penalty,
                # length_penalty=length_penalty
            )

            output_text = tokenizer.decode(outputs[0][len(tokens[0]):], skip_special_tokens=True)

            # print("User input and model output deemed safe.")
            # print(f"Model output:\n{output_text}")
            # print("\n==================================\n")
            # exit()
            return output_text


