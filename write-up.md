# Benchmark write-up

## Question and prediction

What performance question did you choose, and why is it worth investigating?
Briefly describe the three benchmark ideas you considered and why you selected
this one. Record your initial prediction and its rationale before measuring.

## Experimental design

Explain what you varied, measured, and held constant. Describe your workloads,
correctness checks, and how you made the GrayFS/Linux comparison fair. What work
is included in the timing, and what is outside it?

Provide enough detail to reproduce the experiment: environment, comparison
filesystem, mount/cache options, thread count, file sizes, operation counts,
logging settings, initial conditions, warm-up procedure if used, and timing method.
Follow the [assignment requirements](README.md#benchmark), including at least five
measured trials per configuration. Justify your summary method and any exclusions.

## Initial results and interpretation

Link your benchmark code and all raw CSV data. Include a table and graph comparing
GrayFS with the Linux filesystem, and report variability. Describe what you
observed before explaining why you think it happened. Did the results support
your prediction? What alternative explanations should you consider?

## Follow-up experiment

Choose an explanation from your initial results and design at least one follow-up
to test it. Explain your change, controls, and what different outcomes would imply.
You may reuse the same benchmark with a controlled change. Apply the same
correctness checks and measurement requirements, and report the follow-up results
and variability. How did this evidence affect your interpretation?

## Conclusions and limitations

Answer your question to the extent the evidence permits. Connect your reasoning
to your implementation and the systems compared. What conclusions are supported,
what remains uncertain, and what would you investigate next? A particular
performance trend or surprising result is not required.

Put learning and GenAI reflections in [reflection.md](reflection.md).
