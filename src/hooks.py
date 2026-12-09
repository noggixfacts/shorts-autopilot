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


# What decides reach on Shorts / TikTok / Reels, distilled from research (Berger & Milkman 2012 on
# high-arousal emotion and sharing; Loewenstein's information-gap theory of curiosity) and the
# platforms' ranking signals (viewed-vs-swiped-away, watch time / completion, rewatches, shares, saves).
VIRAL_RULES = """WHAT MAKES THIS GO VIRAL (follow all of it):
- The first 2 seconds decide whether people swipe away: open on the most surprising concrete detail,
  never on context or set-up. The on-screen hook_text and sentence 1 must make a promise the video keeps.
- Open a curiosity gap in sentence 1 and keep it open until near the end, then close it with a real,
  specific, satisfying payoff (never bait: the answer must be worth the wait).
- Make the viewer FEEL a high-arousal emotion: awe and wonder first, then surprise, tension or mild
  unease. Avoid flat, sad or lecture-like tones: low-arousal emotion is rarely shared.
- Escalate: every sentence must raise the stakes or add a new twist; cut anything the viewer could predict.
- Concrete beats vague: numbers, names, places, dates and vivid images instead of adjectives.
- Give one line people want to SEND to a friend (social currency: "you won't believe this..." worthy)
  and one detail worth SAVING or re-watching.
- End so the last line loops back into the first or leaves one question that begs a comment, so viewers
  rewatch or reply; never end on a summary.
- Talk to one person ("you"), short spoken sentences, no filler, no greeting, no "like and subscribe"."""

JUDGE = """You are the head of a viral short-video writers' room. Several writers drafted the same video.
Score each draft from 1 to 10 on: stop_power (would the first 2 seconds stop a scroll?), curiosity
(an open question that holds until a real payoff), emotion (awe / surprise / tension felt, not told),
escalation (each line adds something), payoff (surprising, concrete, satisfying), shareability (a line
people would send to a friend), loop (ending that invites a rewatch or a comment) and accuracy
(no doubtful or made-up claims; anything doubtful scores 1-3 here).
{lessons}
Pick the draft most likely to be watched to the end and shared. Accuracy below 6 disqualifies a draft.

Drafts:
{drafts}

Return JSON: {{"scores": [{{"draft": 1, "stop_power": 0, "curiosity": 0, "emotion": 0, "escalation": 0,
"payoff": 0, "shareability": 0, "loop": 0, "accuracy": 0}}], "winner": <draft number>,
"why": "<one sentence>", "improve": ["<up to 3 specific fixes for the winner>"]}}"""

ANGLES = [
    "Angle: a wonder-and-awe reveal that builds to one jaw-dropping payoff.",
    "Angle: a mystery told like a thriller, with a twist halfway through.",
    "Angle: a myth-buster that flips what the viewer believes in the first line.",
    "Angle: a ticking-clock story with real stakes and a surprising outcome.",
]
