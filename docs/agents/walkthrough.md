# Walkthroughs in the real app

A walkthrough shows that a change works in the running app: real browser, real Docker, real servers. It covers what the automated tests can't, so it shouldn't repeat them. Aim for under ten minutes.

## Before

1. Finish the review first. A walkthrough of a build that still changes has to be done again.
2. Start a throwaway Isopod with the change, an account, and a running Java and Bedrock server (about a minute):

   ```bash
   python scripts/walkthrough.py up --name <issue>
   ```

3. Check the everyday actions on both servers. This takes about 40 seconds and replaces clicking through them:

   ```bash
   python scripts/walkthrough.py check --name <issue>
   ```

4. Check what the change does that needs no eyes, such as API answers, files left behind, or two requests at once, with a short script. `from walkthrough import Isopod` gives it a logged-in client.

## The walkthrough itself

Only what someone sees and clicks: the steps for this change, and its failure cases. If someone else does it, such as another agent, their brief needs:

- The address and login that `up` printed, the container's name, and that every other container is off limits.
- What changed, in a few sentences.
- Numbered steps, each with the expected result and the exact command for anything to set up or look up.
- "Wait for a condition, not a fixed time. Do steps together where you can. No screenshots of steps that pass."
- What to report: pass or fail with evidence for each step, how long it took, and other problems split into caused by this change and unrelated.

If the change is fixed afterwards, repeat only the steps the fix touches, and `check`.

## After

```bash
python scripts/walkthrough.py down --name <issue>
```
