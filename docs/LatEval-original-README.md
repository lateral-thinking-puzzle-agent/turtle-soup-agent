# LatEval: An Interactive LLMs Evaluation Benchmark with Incomplete Information from Lateral Thinking Puzzles

>With the evolution of LLMs, they are endowed with impressive logical reasoning, or vertical thinking capabilities. But can they think out of the box? Do they possess proficient lateral thinking abilities? Following the setup of Lateral Thinking Puzzles, we propose a novel evaluation benchmark, LatEval, which assesses the model's lateral thinking within an interactive framework. In our benchmark, we challenge LLMs with 2 aspects: (1) posing high-quality questions that break out of conventional norms but are beneficial for puzzle-solving. (2) integrating existing information to gradually deduce the truth through reasoning. We observe that it is hard for most LLMs to accomplish lateral thinking during interactions. Even the most powerful LLM, GPT-4, faces challenges in achieving satisfactory performance, and for most open-source models, simply completing this task is quite difficult. This evaluation benchmark provides LLMs with a highly challenging and differentiating task that is crucial to an effective AI assistant. 

You can refer to the paper [LatEval: An Interactive LLMs Evaluation Benchmark with Incomplete Information from Lateral Thinking Puzzles](https://arxiv.org/pdf/2308.10855.pdf). 

<img src="assets/intro.jpg" style="zoom:20%;" />

## 📚 Dataset
Dataset is provided under the folder "data/".

```
LatEval
├── chat_api
├── data
│   ├── prompt_template
│   │   ├── Chinese.json
│   │   └── English.json
│   ├── Chinese.json
│   └── English.json
├── src
│   ├── evaluate.py
│   ├── game.py
│   ├── host.py
│   ├── player.py
│   └── process.sh
└── README.md
```

## 🚀 Quick Start

Run

```
python -m src.game --player gpt3.5 --language english --max_turns 20 --host gpt3.5 --clues_mode zero
```

## 🤝 Cite
Please consider citing this paper if you use the code or data from our work.
Thanks a lot :)

```
@article{huang2023lateval,
  title={Lateval: An interactive llms evaluation benchmark with incomplete information from lateral thinking puzzles},
  author={Huang, Shulin and Ma, Shirong and Li, Yinghui and Huang, Mengzuo and Zou, Wuhe and Zhang, Weidong and Zheng, Hai-Tao},
  journal={arXiv preprint arXiv:2308.10855},
  year={2023}
}
```