# What your PC needs

Voix Studio runs on your own PC. It works without a graphics card, only more slowly.

How to read the marks below:

- **tested**: it ran here, on one PC: Ryzen 9 9900X3D, 32 GB of memory, RTX 3070 Ti 8 GB, Windows 11.
- **simulated**: it ran on that same PC, held back on purpose (less card memory, fewer threads, no card used).
- **not tested**: nobody ran it. The line follows the documentation of PyTorch and NVIDIA, or our own estimate.

Every measure below was made with the code of the application and PyTorch 2.11.0, run from Python. On the RTX 3070 Ti,
the button downloaded PyTorch (2.11.0+cu128), tried it and installed it in about 2 minutes; after a restart by hand, one
sentence was made on the card with the small voice model.

## Minimum and advised

| | Minimum | Advised |
|---|---|---|
| Windows | 10 (64-bit), not tested | 11, tested |
| Memory | 16 GB, not tested | 32 GB, tested |
| Processor | 4 cores, simulated (4 threads) | 8 cores or more, simulated (8 threads) |
| Graphics card | none, simulated | NVIDIA RTX with 8 GB, tested (RTX 3070 Ti) |
| NVIDIA driver | 528.33, not tested (RTX 50: the latest, not tested) | the latest (617.42 tested) |
| Free disk | 6 GB without a card, estimate, not tested | 25 GB with a card, estimate, not tested |

A PC with 8 GB of memory and no card is not advised: the small voice model alone took up to 6.8 GB on the processor
here. No 8 GB PC was tested.

## Which card does what

| Your PC | What computes the voices | Voice model advised | Status |
|---|---|---|---|
| RTX 30, 8 GB | card | Qwen 1.7B | tested (RTX 3070 Ti) |
| RTX 20, 30, 40, 50 with 8 GB or more | card | Qwen 1.7B | not tested |
| RTX or GTX 16 with 6 GB | card | Qwen 0.6B | not tested (it fits in 4 GB, next line) |
| RTX or GTX 16 with 4 GB | card, little room left | Qwen 0.6B | simulated |
| Any card with less than 4 GB | processor | Qwen 0.6B | not tested |
| GTX 10 or GTX 900 with 8 GB or more | card | Qwen 1.7B | not tested |
| GTX 10 or GTX 900 with 4 to 6 GB | card | Qwen 0.6B | not tested |
| Older than GTX 900 | processor | Qwen 0.6B | not tested |
| NVIDIA driver older than 528.33 | processor, until you update it | Qwen 0.6B | not tested |
| AMD Radeon | processor | Qwen 0.6B | not tested |
| Intel Arc or Intel graphics | processor | Qwen 0.6B | not tested |
| Laptop with two graphics chips | the NVIDIA one, by the same rules | same rules | not tested |
| Several NVIDIA cards | the best one the graphics engine works on | same rules | not tested |
| NVIDIA card without its driver | processor, until you install it | Qwen 0.6B | not tested |
| No graphics card | processor | Qwen 0.6B | simulated (card not used, processor version of PyTorch) |
| Processor without AVX2 (before about 2013) | processor, slower | Kokoro | simulated with Kokoro only (3.9 s instead of 1.5 s) |

AMD and Intel cards are not used, on purpose. PyTorch has versions for some of them on Windows 11, but we have no
such card to try our voices on, so the application does not promise it.

## How long a sentence takes

Work needed for 10 seconds of speech, once the model is loaded (the first sentence also loads it, 10 to 40 s).

| Voice model | RTX 3070 Ti | Processor, 4 threads | 8 threads | 12 threads |
|---|---|---|---|---|
| Qwen 1.7B | 21 s | not timed | not timed | not timed |
| Qwen 0.6B | 20 s | 43 s | 48 s | 45 s |
| Chatterbox Turbo | 3 s | not timed | 17 s | not timed |
| Kokoro | under 1 s | 2.4 s | 1.5 s | 1.9 s |

More threads do not help Qwen. The processor figures come from one run each, with other programs open. Your PC will
differ. Settings > GPU > **Test one sentence** measures yours.

Memory used at the peak, by the application alone:

| Voice model | Card memory | PC memory with a card | PC memory without a card |
|---|---|---|---|
| Qwen 1.7B | 6.7 GB | 4.5 GB | not measured |
| Qwen 0.6B | 3.3 GB | 2.6 GB | 7 GB |
| Chatterbox Turbo | 6.2 GB | 5.5 GB | 7.7 GB |
| Kokoro | 0.9 GB | 2.3 GB | 1.5 GB |

These are the peaks on an 8 GB card. Held to 6 GB (simulated), Qwen 1.7B still works but takes 30 s instead of 21, and
Chatterbox Turbo 17 s instead of 3. Neither fits in 4 GB (simulated). When that happens the application
keeps your text and finishes on the processor.

## Disk space

| What | Size |
|---|---|
| Installer | 0.6 GB |
| Graphics engine, only with an NVIDIA card | 2.8 GB to download, 4.3 GB once installed, 7.6 GB free while installing |
| Qwen 1.7B | 4.5 GB |
| Qwen 0.6B | 2.5 GB |
| Chatterbox Turbo | 4 GB |
| Kokoro | 0.4 GB |

## Install without a card

1. Run the installer. If Windows shows « Windows protected your PC », click **More info**, then **Run anyway**.
   No administrator rights are needed.
2. Open the application and follow the first screen. It shows what it found and the voice model that fits.
3. Download that voice model. This needs the internet, once.

## Install with an NVIDIA card

1. Update the NVIDIA driver from [nvidia.com](https://www.nvidia.com/en-us/drivers/).
2. Run the installer and open the application. The first screen shows your card.
3. Click **Download and use my card**. The application fetches the official PyTorch for your card from pytorch.org
   (2.6 to 2.8 GB), checks it, tries it on your card and restarts. If the connection drops, click again: it goes on
   where it stopped.
4. Settings > GPU must say « The graphics card is used ».
5. Download the voice model it advises.

PyTorch for NVIDIA cards contains NVIDIA software. The links to the terms are above the button. If anything fails, the
processor stays in charge.

## First try

1. Add a voice: a clean recording of one person, with that person's consent.
2. Settings > GPU > **Test one sentence**. It says what computed the sentence and how long it took.
3. Type a line and generate it.

To choose yourself: Settings > GPU > **Compute the voices with**: Automatic, Graphics card or Processor.

## When something goes wrong

| What you see | What to do |
|---|---|
| « The processor takes over » (memory) | Close games and other apps that use the card, then **Test the card again**. Choose Qwen 0.6B if it comes back. |
| « The processor takes over » (stopped) | Close the application and open it again. If it comes back, update the NVIDIA driver. |
| The driver is missing or too old | Install the latest driver from nvidia.com, then open the application again. |
| The card is not supported | Nothing to repair: the processor is used. |
| The connection to pytorch.org was lost | Click the button again: the download goes on where it stopped. |
| The graphics engine did not start last time | Click **Try the graphics engine again**. If its files are damaged they are deleted, and the next click downloads them again. If it comes back, update the NVIDIA driver. |
| Not enough room | Free the space shown, then try again. |
| Very slow without a card | Use Qwen 0.6B or Kokoro, and close other heavy apps. Kokoro is fast but cannot copy a voice. |

Your text is never lost when the card fails: the same sentence is finished on the processor (tested by making the
card run out of memory, and crash, in the middle of a sentence). When two sentences fail together, both are finished:
that case is checked by automatic tests with a fake voice model, not on a real card.
