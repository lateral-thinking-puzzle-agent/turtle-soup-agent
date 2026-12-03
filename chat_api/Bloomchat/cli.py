import argparse
import json
import sys
#非工作目录
import torch
# print("here")
from .model_handler.deployment import ModelDeployment
from .utils import get_argument_parser, parse_args, print_rank_0

def get_args() -> argparse.Namespace:
    parser = get_argument_parser()
    args = parse_args(parser)
    return args

generate_kwargs = {"do_sample": True, "temperature": 0.9, "repetition_penalty": 1.2, "top_p": 0.95, "max_new_tokens": 500}
sets = {"model_name": "sambanovasystems/BLOOMChat-176B-v1","model_class": "AutoModelForCausalLM","dtype": "int8","deployment_framework": "hf_accelerate","generate_kwargs": generate_kwargs,"max_input_length":100000,"max_batch_size":1}

def get_torch_dtype(dtype_str: str) -> torch.dtype:
    if dtype_str == "bf16":
        return torch.bfloat16
    elif dtype_str == "fp16":
        return torch.float16
    elif dtype_str == "int8":
        return torch.int8
    elif dtype_str == "fp32":
        return torch.float32

# args = get_args()
args = lambda x: x
for key, value in sets.items():
    setattr(args, key, value)
args.dtype = get_torch_dtype(args.dtype)
model = ModelDeployment(args, True)
generate_kwargs = args.generate_kwargs
def get_message(mess_list):
    input_text = ""
    for item in mess_list:
        if item["role"] in ["system","user"]:
            input_text += "<human>: "+item["content"]+"\n"
        elif item["role"] == "assistant":
            input_text += "<bot>: " + item["content"]+"\n"
    modified_input_text=input_text+"<bot>:"

    response = model.generate(text=[modified_input_text], generate_kwargs=generate_kwargs)
    already_lis_mess = [i["content"].strip() for i in mess_list if i["role"] == "assistant"]
    if response.text[0].strip() in already_lis_mess:
        return "{REPEAT}"
    return response.text[0]
    # print("output text:", response.text[0])
    # print("Generated tokens:", response.num_generated_tokens[0])
#get_message([{"role": "system", "content": "You are a helpful assistant."},{"role": "user", "content": "Who are you?"}])
