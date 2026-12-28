# Algorithms by Hand

Learn algorithms and the basics of code, one line at a time.

**Play it: https://jpsferreira.github.io/algorithms-by-hand/**

Thirty short exercises for a first programming course, in Python and MATLAB. Each one is marked out of 20, and your best marks stay in your browser.

| Game | What you do |
|---|---|
| Trace | Follow a Python program line by line and fill in its trace table |
| Complete | Fill the gaps so the program is correct and takes as few steps as possible |
| Break | Find the smallest input that breaks a program that looks right |
| MATLAB | Work out the matrix that each line produces |

## Change it

`index.html` is generated: edit the levels in `build.py` or the page in `template.html`, then run

```sh
python3.12 build.py
```

It needs Python 3.12 and Node, and no packages. The build runs every Python exercise to get its answers, and checks that the JavaScript in Break agrees with the Python shown to students. It stops if they differ.

The MATLAB answers are calculated in Python, not by MATLAB.

Exercise ids are part of saved marks and links, so don't rename them.
