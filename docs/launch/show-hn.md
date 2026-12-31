# Draft: Show HN

**Title:** Show HN: Throughline – a local co-pilot that keeps your place while you present

**Body:**

I built Throughline because I kept losing my place in talks when I went off
script, and teleprompters only work if you read word for word.

It listens while you present, transcribes on-device (faster-whisper + Silero
VAD, CPU only), and matches what you say to your speaker notes by meaning
(model2vec static embeddings), so paraphrasing is fine. An overlay shows the
current point, the next one, and a quiet count of anything you skipped. If you
skip a key section, a "ghost presenter" card summarises what to bring back.
After a rehearsal you get a report: coverage per slide, pace, fillers, pauses.

Some numbers from my M1 (8 GB): the overlay updates 0.86 s (median) after you
finish a phrase; the app opens in about a second; on a labelled set of six
talks, alert precision went from ~8 % in my prototype to ~94 %. The eval
harness and labels are in the repo; I'd love more real recordings.

Nothing is uploaded unless you opt in to a cloud summary provider.

Known gaps: builds aren't code-signed yet; PowerPoint sync on Windows and
real-room microphones need more testing.

<!-- Owner: post only after a signed or clearly-documented release exists. -->
