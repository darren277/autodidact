# Epistemic guardrails

Design rationale for GitHub issue AUTO-002: build habits of metacognition and epistemic
humility into self-directed learning, and mitigate overconfidence in judgments of
self-knowledge. The README names the goal (critical thinking, metacognition, epistemic
humility) and the extra hazard: a fluent, confident LLM tutor can inflate a learner's
sense of understanding.

This document covers why and what. Implementation details go in the docs for each
feature (e.g. `QUIZZES.md`) as they land.

## Decisions (2026-12-14)

- **Calibration of self-knowledge comes first.** Epistemic cognition (sources,
  justification, kinds of claims) follows once calibration is measured.
- **Confidence ratings are required** on every quiz answer. Optional ratings are biased:
  people skip them when they're unsure, which hides the cases that matter most.
- **Guardrails guide; they never gate.** Nothing is blocked. The learner sees the gap
  between what they predicted and what happened.
- **Assistant use is logged** (that it happened, when, where; never the content), so
  answers can be split into aided and unaided.

## Theory in brief

**Monitoring and control.** Nelson & Narens (1990) model metacognition as an object level
and a meta level linked by *monitoring* (judgments about one's own knowledge) and
*control* (study decisions based on those judgments). A guardrail can improve either:
more accurate judgments, or better action on them.

**Cue use and illusions of competence.** Learners judge their learning from cues that are
available at the time, such as fluency, familiarity and ease of processing (Koriat,
1997). These are often poor proxies for durable learning. Rereading and fluent
explanations feel effective; retrieval, spacing and generation feel harder but work
better (Bjork, Dunlosky & Kornell, 2013). A polished LLM answer is an extreme fluency cue.

**AI assistance decouples performance from self-assessment.** Fernandes et al. (2024)
found that people solving LSAT reasoning problems with ChatGPT performed better but
overestimated their performance. The usual Dunning–Kruger pattern disappeared with AI use,
and higher AI literacy went with *less* accurate self-assessment. This is the README's
hazard, measured. The judgment that matters in Autodidact is "I understand this" made
*without* the tutor.

**Testing corrects metacognition.** Retrieval practice beats restudy for retention
(Roediger & Karpicke, 2006), and a test shows the learner what they can't retrieve.
Autodidact already records every quiz answer and schedules spaced review, so tests are the
foundation for everything here.

**Delayed judgments are more accurate.** Judgments of learning (JOLs) made some time after
study predict later recall far better than immediate ones (Nelson & Dunlosky, 1991).
Two qualifications:
- Spellman & Bjork (1992) argued the delayed judgment invites covert retrieval, so it is
  partly practice, not just measurement. Their title states the wider point: predictions
  can change what they predict.
- Weaver & Kelemen (1997) found that some of the effect comes from judgments moving to
  the ends of the scale, but most of it is a real gain in calibration.

Design consequence: delayed predictions should be **cue-only** (show the question, ask for
a prediction, then ask for the answer), and any comparison between conditions has to
allow for the prediction itself having an effect.

**Hypercorrection.** Errors made with high confidence are *more* likely to be corrected
after feedback than low-confidence errors (Butterfield & Metcalfe, 2001), a finding
replicated many times. Butterfield & Metcalfe (2006) found that attention is captured
during feedback on high-confidence errors. So confidence ratings do two jobs: they measure
calibration, and they mark the errors where feedback pays off most. That feedback should
be salient and should wait for the learner, not auto-advance.

**Dunning–Kruger, with care.** Kruger & Dunning (1999) is still debated. Nuhfer et al.
(2016) showed how random noise and common graphing conventions can produce the classic
pattern. Gignac & Zajenkowski (2020) argued it is mostly a statistical artefact; Dunkel et
al. (2023) replied, and Gignac (2024) concluded any real effect is small and confined to
part of the population. What holds either way: self-assessment is noisy for everyone.
So the design does not rest on "novices are uniquely deluded"; it gives every learner an
external criterion to check self-assessment against.

**Epistemic cognition** (Hofer & Pintrich, 1997; Greene, Sandoval & Bråten, 2016) is how
people think about knowledge itself: its certainty, source and justification. In
Autodidact that means: where a claim comes from, how you would check it, and whether it
is settled fact, interpretation or an open question. It matters most for model-written
content (compare "epistemic vigilance", Sperber et al., 2010). This is phase 4.

## What we target

Nelson & Narens' monitoring and control, crossed with what is being judged:

| | Item knowledge (do I know X?) | Claims and sources (how do I know X?) |
|---|---|---|
| **Monitoring** | Confidence on answers; calibration and resolution; delayed predictions | Fact, interpretation or open question? Which passage says so? Is it model-written? |
| **Control** | Confident errors come back sooner; "I think I've got this" checks; restudy what you're unsure of | Verifying; opening the source; "how would I check this?" |

The left column is measurable now from quiz data and is built first. The right column is
harder to measure; it will be captured as behaviour (opening a cited passage, asking for a
source), not as belief questionnaires.

## Measurement

### The confidence scale: certainty-based marking

Learners rate each answer on Gardner-Medwin's certainty-based marking (CBM) scale, as used
in Moodle:

| Certainty | Mark if right | Mark if wrong | Best choice when the chance of being right is |
|---|---|---|---|
| 1 (unsure) | +1 | 0 | under 67% |
| 2 (mid) | +2 | −2 | 67–80% |
| 3 (quite sure) | +3 | −6 | over 80% |

The marks are set so that stating your real certainty maximises your expected mark:
misreporting can't be expected to gain anything, which answers the gaming worry. CBM's
guidance gives target accuracies of roughly 50%, 70% and 90% at levels 1, 2 and 3,
whatever the learner's overall level. Those targets are the reference lines on a
calibration chart.

The rating is **retrospective**: given after answering, before feedback. Delayed,
prospective predictions are a separate mechanism (phase 3).

CBM suits single-response questions. Multi-answer cards are scored right or wrong as a
whole here, so they can carry a rating too, but their calibration should be reportable
separately.

### Metrics

To score ratings as probabilities, each level maps to a nominal probability: **0.5, 0.7,
0.9** (CBM's targets). This mapping is a convention, and the metrics say so where shown.

- **Brier score** over a set of answers: mean of (p − outcome)². It is a strictly proper
  scoring rule, adds up across answers, and works per user.
- **Murphy decomposition** (Murphy, 1973): Brier = reliability − resolution + uncertainty.
  - *Reliability* is calibration error (lower is better): how far each level's actual
    accuracy is from its nominal probability, weighted by use.
  - *Resolution* (higher is better): how much accuracy differs between the levels the
    learner uses. Someone who always says "2" has zero resolution.
  - *Uncertainty* depends only on the base rate of correct answers, so it is not a
    metacognitive measure; it is reported to make the other two interpretable.
  With three levels the decomposition is exact, since the forecasts take only three values.
- **Bias** (over- or underconfidence): mean nominal probability minus accuracy.
- **Per-level accuracy** with a Wilson interval, for the calibration chart. Levels with
  few answers are shown as uncertain, not hidden and not over-read.
- **Secondary:** AUROC of certainty against correctness (resolution as discrimination).

Goodman–Kruskal gamma, the traditional resolution measure in metamemory research, is not
the main metric. Confidence–accuracy correlations such as gamma are confounded by task
performance and by overall confidence (Fleming & Lau, 2014), so a learner's gamma on an
easy deck can't be compared with their gamma on a hard one, and with a few dozen answers
it is noisy. meta-d′ handles the confounds but needs more trials per person than a
self-study app gathers.

### Aided and unaided answers

Every answer records whether the learner used the assistant in the 30 minutes before
answering (any surface: lesson tutor, general chat, objective generator). Metrics are
reported for unaided answers by default, with aided ones alongside. The size of the gap
between them is itself worth showing the learner.

The window is a first guess and lives in one constant. Assistant events record surface,
lesson and time only: no question or answer text.

### Two predictors, one outcome

`lib/edu/mastery.py` already predicts each card's recall from its spaced-repetition row.
The learner's certainty is a second prediction of the same outcome. Both can be
Brier-scored against what happens next, which shows where the learner knows something the
schedule doesn't, and the reverse.

### What success looks like

For a learner, over time, on unaided answers: reliability falls, bias moves toward zero,
resolution rises. For the project, whether guardrails work can only be judged against a
comparison (opt-in experiments or exported data); that is out of scope until there are
users.

## Mechanisms and phases

**Phase 1: framing.** This document.

**Phase 2: instrumentation.**
- `quiz_answer.certainty` (1–3, required for new answers) and `quiz_answer.aided`
  (computed and stored when the answer is recorded, so later changes to the window don't
  rewrite history).
- An `assistant_event` table, written whenever an assistant request is accepted.
- The three certainty buttons *are* the submit control (keys 1, 2, 3), in both quiz modes.
  Multiple choice becomes pick-then-rate.
- `lib/metacog/`: CBM marks, nominal probabilities, Brier and its decomposition, bias,
  per-level accuracy, AUROC; tested against hand-computed cases.
- No calibration view yet beyond the run summary.

**Phase 3: feedback loops.**
- A calibration view (overall, per deck or module, over time; unaided by default), framed
  as a skill to improve, not a grade.
- Confidence-aware scheduling: a certainty-3 error is flagged as a confident error, shows
  its explanation first, waits for the learner, and returns sooner. A certainty-1 correct
  answer is treated as not yet learned for interval growth.
- Delayed, cue-only predictions at lesson completion, compared later with spaced-review
  results on that lesson's cards.
- "Mark as complete" becomes "I think I've got this": a quick check and the
  prediction-vs-result gap, never a block.

**Phase 4: reflection and sources.**
- Explain-it-back (illusion of explanatory depth; Rozenblit & Keil, 2002), with model
  feedback anchored to the lesson text and labelled as model feedback.
- The assistant cites the lesson passage it relies on, or says it is going beyond it;
  claims tagged fact, interpretation or open question; "how would you verify this?"
- Labels on model-generated lessons, objectives and quizzes until a human has reviewed
  them.
- Reflection checkpoints on the module wrap-up page.

## Risks

- **Fatigue.** Required ratings cost a tap per answer; folding them into the submit
  control keeps that to one. Watch for all-one-level patterns (zero resolution) as a sign
  of clicking through.
- **Motivation.** Seeing overconfidence can discourage. Frame calibration as a skill,
  show improvement over time, and never rank learners against each other.
- **Privacy.** Confidence, calibration and assistant-use data is personal: per user,
  private by default, and out of any teacher view unless the learner opts in.
- **Validity of model feedback.** A model critiquing explanations can itself be
  confidently wrong. Keep it anchored to lesson text and labelled.
- **Reactivity.** Asking for confidence changes behaviour (that is partly the point), so
  ratings are not a neutral window on "true" metacognition.

## References

Bjork, R. A., Dunlosky, J., & Kornell, N. (2013). Self-regulated learning: Beliefs,
techniques, and illusions. *Annual Review of Psychology, 64*, 417–444.
https://doi.org/10.1146/annurev-psych-113011-143823

Butterfield, B., & Metcalfe, J. (2001). Errors committed with high confidence are
hypercorrected. *Journal of Experimental Psychology: Learning, Memory, and Cognition,
27*(6), 1491–1494.

Butterfield, B., & Metcalfe, J. (2006). The correction of errors committed with high
confidence. *Metacognition and Learning, 1*, 69–84.
https://doi.org/10.1007/s11409-006-6894-z

Dunkel, C. S., Nedelec, J. L., & van der Linden, D. (2023). Reevaluating the
Dunning-Kruger effect: A response to and replication of Gignac and Zajenkowski (2020).
*Intelligence, 96*, 101717. https://doi.org/10.1016/j.intell.2022.101717

Fernandes, D., Villa, S., Nicholls, S., Haavisto, O., et al. (2024). AI makes you smarter
but none the wiser: The disconnect between performance and metacognition. Preprint:
https://arxiv.org/abs/2409.16708 *(a peer-reviewed version exists; cite that once checked)*

Fleming, S. M., & Lau, H. C. (2014). How to measure metacognition. *Frontiers in Human
Neuroscience, 8*, 443. https://doi.org/10.3389/fnhum.2014.00443

Gardner-Medwin, A. R. Certainty-based marking. As implemented in Moodle:
https://docs.moodle.org/en/Using_certainty-based_marking

Gignac, G. E. (2024). Rethinking the Dunning-Kruger effect: Negligible influence on a
limited segment of the population. *Intelligence, 104*.

Gignac, G. E., & Zajenkowski, M. (2020). The Dunning-Kruger effect is (mostly) a
statistical artefact: Valid approaches to testing the hypothesis with individual
differences data. *Intelligence*.

Kruger, J., & Dunning, D. (1999). Unskilled and unaware of it. *Journal of Personality
and Social Psychology, 77*(6), 1121–1134.

Murphy, A. H. (1973). A new vector partition of the probability score. *Journal of
Applied Meteorology, 12*, 595–600.
https://doi.org/10.1175/1520-0450(1973)012<0595:ANVPOT>2.0.CO;2

Nelson, T. O., & Dunlosky, J. (1991). When people's judgments of learning (JOLs) are
extremely accurate at predicting subsequent recall: The "delayed-JOL effect".
*Psychological Science, 2*(4), 267–270.

Nuhfer, E., Cogan, C., Fleisher, S., Gaze, E., & Wirth, K. (2016). Random number
simulations reveal how random noise affects the measurements and graphical portrayals of
self-assessed competency. *Numeracy, 9*(1), 4. https://doi.org/10.5038/1936-4660.9.1.4

Spellman, B. A., & Bjork, R. A. (1992). When predictions create reality: Judgments of
learning may alter what they are intended to assess. *Psychological Science, 3*,
315–316.

Weaver, C. A., & Kelemen, W. L. (1997). Judgments of learning at delays: Shifts in
response patterns or increased metamemory accuracy? *Psychological Science, 8*.

**Not yet checked against the source** (cited from memory; verify before relying on
specifics): Flavell (1979); Nelson & Narens (1990); Koriat (1997); Roediger & Karpicke
(2006); Hofer & Pintrich (1997); Greene, Sandoval & Bråten (2016); Sperber et al. (2010);
Rozenblit & Keil (2002); Chi et al. on self-explanation. Page numbers for Kruger & Dunning
(1999), Nelson & Dunlosky (1991) and Spellman & Bjork (1992) are also from memory.
