# Reflection

* Reflect on building GrayFS. What did you learn about filesystem callbacks,
  byte buffers, error handling, and synchronization? What was hardest to debug?
  in terms of filesystem callbacks, I used the helper functions provided in gfs-helper, which in turn used some ordinary system calls. byte buffers was again really managed by the filler() function, so I didn't do much in that regard. In terms of error handling, the tedious process of verifying all inputs across multiple conditions reminded me heavily of phase 1, as we are essentialy doing the same stuff here. in terms of synchronization, nothing was quite new as there was only one lock that was obtained before any operation and released upon exiting (like a nonpremptive CPU scheduler).
* If you used permitted GenAI assistance for GrayFS, which bot did you use?
  What worked and what did not? Link your required implementation transcripts.
  If you did not use it, state that and describe your learning process.
  I used the ChatGPT agent on [GenAI.mil](https://chatgpt.genai.mil/share/bc36c7ed-1dc5-43c3-ae1b-e41f53b4ef31). asking it to look and debug lines of code was not useful, but when I pointed it towards something that I thought was causing an issue, it picked up on it and elaborated further. 
* Reflect on collaborating with GenAI to create and investigate your benchmark.
  Which model/provider did you use? How did you evaluate its experimental advice,
  and what worked or did not work? Discuss how your understanding changed during
  the investigation; document the experimental design and results in the write-up.
For the benchmark, I relied heavily on AI to come up with ideas and options for me to execute. I used Claude Opus 5.5 at ultracode thinking. The experiment was to figure out how small file operations might change based on the size of the directory, compared with Linux. GrayFS ultimately did slow as the directory grew in entries, approximately 20 ns for each file in it, with the most delay in create, and the least in unlink. this caused grayFS to be 83-207x slower than tmpfs at the max number of entries tested (16000). linux tmpfs stayed the same essentially in terms of delay. Follow ups led by AI showed that this was a result of GrayFS scanning the directory's unsorted linked list on every call. Thus, when we removed files into another directory, the slowdown was removed. We also saw that if the file happened to be earlier in the list, then the cost was lower, so it is not necessary the list length but just the file's position in that list. I figured grayFS would be slower than a professional implementation, but I did not realize that it would very so widely based on the operation. It made me rethink about what unlink does and why it has a nominal cost in comparison to making a file object.
* Did GenAI help or hinder your learning? Give concrete examples and explain
  how you verified its suggestions.
  It mildly helped my learning by providing me with a description of a thing with the context of that thing being a part of this project. For example, I was curious about the tv array spec for the utimes function, so I asked it about it, and I learned that the nanosecond scale is actually used to also say if you should update the time with current time or omit the time. I verified it by testing it.

Complete the separate acknowledgement statement in [DAAW.md](DAAW.md).
