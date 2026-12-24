# Capataz

[Español](README.md)

An office of AI agents that runs on your own machine. You write a job for the foreman (*capataz* in Spanish). The foreman
asks for whatever is missing, splits the job into tasks and sends each one to the model that fits best. When the team
delivers, the foreman reviews the work and tells you what is done, what is missing and how much it cost.

You watch it on a local page, with each agent at a desk.

![The office, with the foreman at the back, four agents at their desks and the chat on the right](docs/oficina.png)

This is a prototype for text jobs. The agents write, but they do not create files or run commands yet. The interface and the
detailed docs are in Spanish.

## Try it

You need [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/oscaar90/capataz
cd capataz
uv sync
uv run capataz
```

Open http://127.0.0.1:8600. With no model connected it starts in demo mode, which walks through a job with fixed answers and
costs nothing.

## Connect your models

Click «Modelos», pick a provider, paste your key and choose a model from the list. Claude uses the official Anthropic SDK.
Gemini, OpenAI, Grok, a local server or anything else go through the OpenAI-compatible API. You can have several providers
at the same time.

Keys go to the system keyring, never to a file. That needs `secret-tool`, which is a Linux tool. Without it, export the
variable for the key before starting, for example `CAPATAZ_CLAVE_CLAUDE`.

You decide who assigns the work. In manual mode you tick the models that take part. In automatic mode you only choose the
foreman, who decides how many agents to use and which model each one gets, based on price and what each model is good at.

## What it does

- Asks before assigning work, with a limit on the number of rounds.
- Assigns up to 6 tasks, in parallel when possible, and explains why it picks each model and why it leaves the others out.
- Reads the files you attach and the web pages you mention in the job.
- Reviews the deliveries and, if the team can fix something on its own, starts one correction round.
- Separates what is finished from what you need to decide.
- Leaves an HTML report with every prompt, every answer, the time and the cost.
- Can be stopped at any time without losing what has already been delivered.

## What I have measured so far

Two made-up jobs, with traps planted on purpose. Costs are worked out from each provider's prices.

| Job | Models | Tasks | Calls | Time | Cost |
|---|---|---|---|---|---|
| Preparing the opening of a bakery | Opus 5.6, Sonnet 5.6 and Haiku 5.5 | 10 | 16 | 5 min 35 s | $0.82 |
| Comments, poster and accounts for a bike shop | Opus 5.6, Haiku 5.5 and Gemini 3.6 Flash | 7 | 12 | 2 min 50 s | $0.39 |

In the second one the foreman took 96% of the cost and had almost solved the job before assigning it. I still do not know
whether the team is worth it compared with a single model. That is what I am going to measure next.

## Known limitations

- Jobs live in memory and are lost when you close the office. Download the report first.
- The money cap is off by default. What limits a request is 30 calls, 6 tasks and the time per call.
- With Gemini, the cost shown is lower than the real one, because thinking tokens are not counted.
- When reviewing, the foreman does not know which model did each task.
- The filter for web page screenshots does not check redirects. Do not mention pages you do not trust.
- The downloaded report loads external images that a model may have put in its text.
- Only tested on Linux.

## Privacy

The office only listens on your machine and sends nothing to any server of its own. What does leave your machine is the text of
the job and its attachments, which goes to the providers of the models you connect. Do not include anything you would not
send them.

## More

- [How it works inside](docs/funcionamiento.md) (in Spanish)
- [Rules for the agents that work on this code](AGENTS.md) (in Spanish)

The 147 tests use fake models. They do not call any AI or touch the network.

```sh
uv run pytest -q
```

I build it with help from Claude Code. If you try it and something breaks, open an issue and tell me what you were doing.

## License

[MIT](LICENSE)
