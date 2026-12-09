"""Proven opening-line formulas for facts shorts.

Adapted for a facts / story channel from the hook library in jakeschincariol/youtube-agent-skill
(MIT licence, see third_party/youtube-agent-skill-LICENSE). Their shapes and failure notes, our examples.
"""

FORMULAS = [
    ("The Statistic", "a number nobody knew, stated flat, then what it means",
     "Your body replaces about 1% of its red blood cells every single day."),
    ("The Impossible Claim", "something that sounds untrue, then prove it",
     "There is a lake in Tanzania that turns animals to stone."),
    ("The Superlative", "the single strangest/deadliest/oldest of its kind, named",
     "This is the loneliest whale on Earth, and nobody has ever seen it."),
    ("The Question", "the exact question the viewer has wondered about",
     "Why do you never remember the moment you fall asleep?"),
    ("The Mistake", "a common belief the viewer can check in one second is wrong",
     "Goldfish don't have a three-second memory. They can remember for months."),
    ("Contrarian Flip", "state what everyone believes, then reject it, with proof right after",
     "Everyone thinks Napoleon was short. He was taller than most Frenchmen."),
    ("The Reveal", "promise one specific thing will be shown, then show it early",
     "This is the only photo ever taken of a live giant squid in the deep sea."),
    ("The Warning", "a real cost the viewer is about to pay (use rarely)",
     "Never wake a sleepwalker the way the movies do it."),
    ("The Insider", "how a system really works, from the inside",
     "Airlines quietly overbook every flight, and there's a formula for it."),
    ("Before and After", "two states, one sharp cut between them",
     "In 1900 this was a fishing village. Fifty years later it was Dubai."),
    ("The Origin", "where something everyone knows actually came from",
     "The 'OK' sign started as a joke about a spelling mistake."),
]

FAILS = ("Rules: confirm the title in the first sentence; one idea only; specific beats big (a number, "
         "a name or a date instead of an adjective); never open with who we are or ask for a follow first; "
         "a statistic must be real and well established.")


def prompt_list() -> str:
    lines = [f'  - {n}: {s}. e.g. "{e}"' for n, s, e in FORMULAS]
    return "Build sentence 1 on ONE of these proven hook formulas (vary them between videos):\n" + \
        "\n".join(lines) + "\n  " + FAILS
