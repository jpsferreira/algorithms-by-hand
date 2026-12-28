"""Build index.html: run every level in real Python and embed the results in template.html."""
import ast
import copy
import itertools
import json
import logging
import random
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
log = logging.getLogger("build")
STEP_LIMIT = 3000


class TooManySteps(Exception):
    """The program did not stop."""


def run(src: str, args: list, keep: bool = False):
    """Run the single function in src. Returns (result, executed lines, [(line, locals)])."""
    space: dict = {}
    exec(compile(src, "<level>", "exec"), space)
    fn = next(v for v in space.values() if callable(v) and hasattr(v, "__code__"))
    seen: list = []
    count = 0

    def tracer(frame, event, _arg):
        nonlocal count
        if frame.f_code is not fn.__code__:
            return None
        if event == "line":
            count += 1
            if count > STEP_LIMIT:
                raise TooManySteps
            if keep:
                seen.append((frame.f_lineno, copy.deepcopy(frame.f_locals)))
        return tracer

    old = sys.gettrace()
    sys.settrace(tracer)
    try:
        result = fn(*copy.deepcopy(args))
    finally:
        sys.settrace(old)
    return result, count, seen


class Substitute(ast.NodeTransformer):
    """Replace names and elements by their values: x[i] > maximo becomes 11 > 19."""

    def __init__(self, env: dict):
        self.env = env

    def value(self, node):
        try:
            v = eval(compile(ast.Expression(copy.deepcopy(node)), "", "eval"), {}, self.env)
        except Exception:
            return node
        return ast.Constant(v) if type(v) is int else node

    def visit_Name(self, node):
        return self.value(node)

    def visit_Subscript(self, node):
        return self.value(node)

    def visit_Call(self, node):
        return self.value(node)


def evaluate(node, env):
    return eval(compile(ast.Expression(copy.deepcopy(node)), "", "eval"), {}, env)


def element(node, env):
    """x[i] -> ['x', [3]]; a[i][j] -> ['a', [1, 2]]."""
    idx = []
    while isinstance(node, ast.Subscript):
        idx.insert(0, evaluate(node.slice, env))
        node = node.value
    return [node.id, idx]


def trace(src: str, args: list) -> dict:
    """The run as steps: conditions, and assignments with the value each one stores."""
    result, _, seen = run(src, args, keep=True)
    # A list comprehension reports its own line once per element: keep the first.
    seen = [e for k, e in enumerate(seen) if k == 0 or e[0] != seen[k - 1][0]]
    nodes = {n.lineno: n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.stmt)}
    params = [a.arg for a in ast.parse(src).body[0].args.args]
    steps = []
    for k, (line, env) in enumerate(seen):
        node, after = nodes[line], (seen[k + 1][1] if k + 1 < len(seen) else None)
        expr = getattr(node, "test", None) or (node.value if isinstance(node, (ast.Assign, ast.AugAssign)) else None)
        step = {"l": line}
        if isinstance(node, (ast.For, ast.While)):
            step["h"] = node.col_offset  # a loop head starts a new row in the trace table
        if expr is not None:
            step["e"] = ast.unparse(expr)
            step["w"] = ast.unparse(Substitute(env).visit(copy.deepcopy(expr)))
            step["r"] = [element(n, env) for n in ast.walk(expr)
                         if isinstance(n, ast.Subscript) and type(evaluate(n, env)) is int]
        if isinstance(node, (ast.If, ast.While)):
            step |= {"c": bool(evaluate(node.test, env)), "q": ast.unparse(node.test)}
        elif isinstance(node, ast.Assign):
            name, idx = element(node.targets[0], env)
            value = after[name]
            for i in idx:
                value = value[i]
            step |= {"n": name, "i": idx, "v": value, "ask": type(value) is int}
        elif isinstance(node, ast.For):
            name = node.target.id
            if after is None or after.get(name) == env.get(name):
                continue
            step |= {"n": name, "i": [], "v": after[name], "ask": False}
        else:
            continue
        steps.append(step)
    return {"args": dict(zip(params, args)), "steps": steps, "result": repr(result)}


def vectors(values, longest, shortest=0):
    return [[list(v)] for n in range(shortest, longest + 1) for v in itertools.product(values, repeat=n)]


def show(args):
    return ", ".join(repr(a) for a in args)


def outcome(src, args):
    try:
        result, count, _ = run(src, args)
        return repr(result), count
    except TooManySteps:
        return "the program never stops", STEP_LIMIT
    except Exception as e:
        return f"error: {type(e).__name__}", 0


def complete(level: dict) -> dict:
    """Run every combination of options on every input."""
    ref, inputs = level.pop("ref"), level.pop("inputs")
    want = [repr(ref(*copy.deepcopy(a))) for a in inputs]
    table = {}
    for combo in itertools.product(*(range(len(g)) for g in level["gaps"])):
        src = level["code"]
        for k, c in enumerate(combo):
            src = src.replace(f"@{k}", level["gaps"][k][c])
        worst = (0, "")
        for args, w in zip(inputs, want):
            got, count = outcome(src, args)
            if got != w:
                table["".join(map(str, combo))] = {"in": show(args), "want": w, "got": got}
                break
            worst = max(worst, (count, show(args)), key=lambda t: t[0])
        else:
            table["".join(map(str, combo))] = {"ok": 1, "steps": worst[0], "worst": worst[1]}
    good = [r["steps"] for r in table.values() if r.get("ok")]
    assert good, level["id"]
    return level | {"table": table, "best": min(good), "tests": len(inputs)}


def small_matrices():
    rng = random.Random(1)
    m = lambda r, c: [[rng.randint(-3, 5) for _ in range(c)] for _ in range(r)]
    return [[m(a, b), m(b, c)] for a, b, c in itertools.product((1, 2, 3), repeat=3) for _ in range(3)]


def product(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))] for i in range(len(a))]


def is_prime(n):
    return n > 1 and all(n % d for d in range(2, n))


def last_max(x):
    return max(x), len(x) - 1 - x[::-1].index(max(x))


def swap_extremes(x):
    a, b = x.index(max(x)), x.index(min(x))
    x[a], x[b] = x[b], x[a]
    return x


TRACE = [
 dict(id="maximo", t="Largest value and its position", ref="Exercise sheet 2, question 8", tip="The test is >, so you keep the position of the first largest value. With >= you would keep the last one.",
  code="""def max_pos(x):
    largest = x[0]
    pos = 0
    for i in range(1, len(x)):
        if x[i] > largest:
            largest = x[i]
            pos = i
    return largest, pos""", runs=[[[7, 12, 9, 12, 15]], [[4, 3, 8, 8, 6]], [[-5, -2, -9, 0, -1]]]),
 dict(id="armstrong", t="Armstrong numbers", ref="Exercise sheet 1, question 20", tip="n % 10 gives the last digit and n // 10 throws it away. That is how you walk through the digits of any number.",
  code="""def sum_of_cubes(n):
    total = 0
    while n > 0:
        digit = n % 10
        total = total + digit**3
        n = n // 10
    return total""", runs=[[371], [204], [153]]),
 dict(id="fibonacci", t="Fibonacci without a vector", ref="Lecture 6", tip="The order of the last two lines matters. Swap them and the old value of last is lost.",
  code="""def fibonacci(n):
    last = 1
    previous = 1
    for i in range(3, n + 1):
        term = last + previous
        previous = last
        last = term
    return last""", runs=[[6], [7], [5]]),
 dict(id="inverter", t="Reverse a vector", ref="Exercise sheet 2, question 15", tip="n // 2 swaps are enough. If the loop ran to n, each pair would swap twice and the vector would end up as it started.",
  code="""def reverse(x):
    n = len(x)
    for i in range(n // 2):
        aux = x[i]
        x[i] = x[n - 1 - i]
        x[n - 1 - i] = aux
    return x""", runs=[[[3, 4, 0, 9, 15]], [[8, 1, 6, 2]], [[5, -1, 7, 7, 2, 10]]]),
 dict(id="matriz", t="Define a matrix", ref="Exam-style question", tip="Python indices start at 0. In the first row i = 0, so anything multiplied by i is zero.",
  code="""def define_mat(n):
    a = [[0] * n for k in range(n)]
    for i in range(n):
        for j in range(n):
            if i <= j:
                a[i][j] = i * (j + 1)
            else:
                a[i][j] = i - j
    return a""", runs=[[3]]),
 dict(id="acumula", t="Rows that pile up", ref="Exam-style question", tip="Row i - 1 has already changed by the time you reach row i. On paper, this is the easiest mistake to make.",
  code="""def transform(a):
    for i in range(1, len(a)):
        for j in range(len(a[0])):
            a[i][j] = a[i][j] + a[i - 1][j]
    return a""", runs=[[[[1, 4, 2], [3, -1, 0], [2, 5, 1]]], [[[2, 0, -3], [1, 1, 6], [4, -2, 3]]], [[[5, 1, 1], [0, 2, -4], [-3, 3, 7]]]]),
]

COMPLETE = [
 dict(id="ultimo-maximo", t="The last largest value", ref="Exercise sheet 1, question 9", goal="Return the largest element and the position where it appears last.",
  code="""def last_max(x):
    largest = @0
    pos = 0
    for i in range(1, len(x)):
        if x[i] @1 largest:
            largest = x[i]
            pos = i
    return largest, pos""", gaps=[["0", "x[0]"], [">", ">=", "=="]], ref_=last_max, inputs=vectors([-2, -1, 0, 1, 2], 4, 1)),
 dict(id="trocar", t="Swap largest and smallest", ref="Exercise sheet 2, question 9", goal="imax and imin already hold the right positions. Make the swap in three lines.",
  code="""def swap(x):
    imax = 0
    imin = 0
    for i in range(1, len(x)):
        if x[i] > x[imax]:
            imax = i
        if x[i] < x[imin]:
            imin = i
    @0
    @1
    @2
    return x""", gaps=[["x[imax] = x[imin]", "x[imin] = aux", "aux = x[imax]"]] * 3, ref_=swap_extremes, inputs=vectors([-1, 0, 1, 2], 4, 1)),
 dict(id="inverter-poupado", t="Reverse in half the steps", ref="Exercise sheet 2, question 15", goal="Reverse the order of the elements of the vector.",
  code="""def reverse(x):
    n = len(x)
    for i in range(@0):
        aux = x[i]
        x[i] = x[@1]
        x[@1] = aux
    return x""", gaps=[["n", "n // 2", "n // 2 + 1"], ["n - i", "n - 1 - i", "n - i + 1"]], ref_=lambda x: x[::-1], inputs=vectors([0, 1, 2, 3], 5)),
 dict(id="primo", t="Prime without waste", ref="Exercise sheet 1, question 17", goal="Return True if n is prime. More than one answer is correct, but only one earns 20.",
  code="""def is_prime(n):
    if n < @0:
        return False
    for d in range(2, @1):
        if n % d == 0:
            return False
    return True""", gaps=[["1", "2", "3"], ["n", "n // 2", "n // 2 + 1", "int(n**0.5)", "int(n**0.5) + 1"]], ref_=is_prime, inputs=[[n] for n in range(1, 102)]),
 dict(id="capicua", t="Palindromic number", ref="Exam-style question", goal="Return True if n reads the same both ways, without using text functions.",
  code="""def palindrome(n):
    original = n
    reverse = 0
    while @0:
        reverse = @1
        n = n // 10
    return reverse == @2""", gaps=[["n > 9", "n > 0"], ["reverse + n % 10", "reverse * 10 + n % 10", "reverse + 10 * n"], ["n", "original"]], ref_=lambda n: str(n) == str(n)[::-1], inputs=[[n] for n in range(1, 1300)]),
 dict(id="produto", t="Matrix product", ref="Exercise sheet 3, question 12", goal="Compute C = A B. A has as many columns as B has rows.",
  code="""def product(A, B):
    C = [[0] * len(B[0]) for i in range(len(A))]
    for i in range(len(A)):
        for j in range(@0):
            for k in range(@1):
                C[i][j] = C[i][j] + @2
    return C""", gaps=[["len(A)", "len(B)", "len(B[0])"], ["len(A)", "len(B)", "len(B[0])"], ["A[i][k] * B[k][j]", "A[i][j] * B[i][j]", "A[k][i] * B[j][k]"]], ref_=product, inputs=small_matrices()),
]


def second(x):
    return max(v for v in x if v < max(x))


BREAK = [
 dict(id="max-zero", t="The suspicious maximum", ref="Exercise sheet 2, question 8", kind="vec", goal="It should return the largest element of the vector.", why="Starting at 0 assumes that some value is positive. Always start from the first element, x[0].",
  code="""def maximum(x):
    largest = 0
    for i in range(len(x)):
        if x[i] > largest:
            largest = x[i]
    return largest""", ref_=max, inputs=vectors(range(-2, 3), 4, 1)),
 dict(id="primo-falso", t="The prime that isn't", ref="Exercise sheet 1, question 17", kind="int", goal="It should return True only when n is prime.", why="range leaves out its upper limit. The + 1 is missing, so squares of primes pass as primes.",
  code="""def is_prime(n):
    if n < 2:
        return False
    for d in range(2, int(n**0.5)):
        if n % d == 0:
            return False
    return True""", ref_=is_prime, inputs=[[n] for n in range(1, 1500)]),
 dict(id="segundo", t="Second largest", ref="Computer-test-style question", kind="vec", goal="It should return the largest value below the maximum. The vector has at least two different values.", why="If the maximum comes first, second starts with that same value and nothing can ever replace it.",
  code="""def second_largest(x):
    largest = x[0]
    second = x[0]
    for i in range(1, len(x)):
        if x[i] > largest:
            second = largest
            largest = x[i]
        elif x[i] > second and x[i] < largest:
            second = x[i]
    return second""", ref_=second, inputs=[a for a in vectors(range(-2, 3), 4, 2) if len(set(a[0])) > 1]),
 dict(id="repetidos", t="Repeats on the loose", ref="Exercise sheet 2, question 18", kind="vec", goal="It should return the vector without repeated elements, in order of appearance.", why="It only compares neighbours. Two equal values with another between them slip through: you have to search the whole of y.",
  code="""def no_repeats(x):
    y = [x[0]]
    for i in range(1, len(x)):
        if x[i] != x[i - 1]:
            y.append(x[i])
    return y""", ref_=lambda x: list(dict.fromkeys(x)), inputs=vectors(range(-1, 3), 5, 1)),
 dict(id="ordenar", t="Almost sorted", ref="Exam-style question", kind="vec", goal="It should sort the vector in increasing order.", why="One pass only guarantees that the largest value reaches the end. The others need more passes, which means a second loop.",
  code="""def sort(x):
    for i in range(len(x) - 1):
        if x[i] > x[i + 1]:
            aux = x[i]
            x[i] = x[i + 1]
            x[i + 1] = aux
    return x""", ref_=sorted, inputs=vectors(range(-1, 3), 5, 1)),
 dict(id="capicua-falsa", t="False palindrome", ref="Exam-style question", kind="int", goal="It should return True only when n reads the same both ways.", why="It only compares the first digit with the last. That is enough up to three digits, but not from four on.",
  code="""def palindrome(n):
    last = n % 10
    first = n
    while first > 9:
        first = first // 10
    return first == last""", ref_=lambda n: str(n) == str(n)[::-1], inputs=[[n] for n in range(1, 1500)]),
]


def m1(a):
    b = [[r[0], r[2], r[3]] for r in a]
    c = [r[:2] + [2 * r[1]] for r in b]
    return [b, c, c + [[sum(k) for k in zip(*c)]]]


def m2(c):
    f = [i + 1 for i, v in enumerate(c) if v >= 50]
    d = [0 if v >= 50 else v for v in c]
    return [[f], [d], [[sum(d)]]]


def m3(b):
    return [[[v * v for v in b]], [[v**3 for v in b]], [[sum(v * v for v in b)]], [[p * q for q in b] for p in b]]


def m4(j):
    g = [[i * v for v in j] for i in (1, 2, 3)]
    return [[j], g, [[g[1][0], g[1][-1]], [g[2][0], g[2][-1]]]]


def m_index(x):
    grown = [*x, 7]
    return [[x], [x[1::2]], [grown], [[grown[0], grown[-1], grown[0]]]]


def m_grow(n, v):
    w = [0] * (n - 1) + [v]
    odd = [4 if i % 2 == 0 and i < 5 else e for i, e in enumerate(w)]
    cut = odd[:-1]
    return [[w], [odd], [cut], [cut, [2 * e for e in cut]]]


def m_blocks(a):
    b = [a[0] + [1, 0], a[1] + [0, 1]]
    c = [*b, [1] * 4]
    return [b, c, [r[2:] for r in c[1:]], [[r[0] for r in c]]]


def m_max(a):
    return [[[max(c) for c in zip(*a)]], [[max(r)] for r in a], [[max(v, 2) for v in r] for r in a], [[sum(r)] for r in a], [[max(map(max, a))]]]


def m_mask(x):
    mask = [int(v > 5) for v in x]
    return [[mask], [[sum(mask)]], [[v for v in x if is_prime(v)]], [[0 if 5 < v < 10 else v for v in x]]]


def m_factorial(n):
    v = [1]
    for k in range(2, n + 1):
        v.append(v[-1] * k)
    return [[v], [[q - p for p, q in itertools.pairwise(v)]]]


def m_while(limit):
    a = [1]
    while a[-1] < limit:
        a.append(a[-1] + (len(a) + 1) ** 2)
    return [[a], [[len(a)]], [[next(i + 1 for i, v in enumerate(a) if v > 10)]]]


def m_function(a):
    b = [[i + 1 if v < 0 else v for v in r] for i, r in enumerate(a)]
    b.append([sum(c) for c in zip(*b)])
    return [b, [[len(b), len(b[0])]], [[r[0] for r in a]]]


def mat(a):
    return "[" + "; ".join(" ".join(map(str, r)) for r in a) + "]"


A1 = [[[1, 9, 3, 4], [5, 9, 7, 8]], [[2, 0, 6, 1], [4, 0, -1, 5]]]
C2 = [[24, 55, 78, 2, 45], [50, 7, 49, 90, 10]]
B3 = [[1, -2, 3], [2, 0, -1]]
# asks: (1-based line whose result is asked, variable)
MATLAB = [
 dict(id="m-colunas", t="Delete and join", ref="MATLAB sheet, question 4", tip="A(:,2)=[] deletes the whole column, and end now means the new last column.",
  asks=[[2, "A"], [3, "A"], [4, "B"]], runs=[dict(code=f"A = {mat(a)};\nA(:,2) = [];\nA(:,end) = 2*A(:,end-1);\nB = [A; sum(A)]", out=m1(a)) for a in A1]),
 dict(id="m-find", t="find gives positions", ref="MATLAB sheet, question 4", tip="find returns indices, not values. And in MATLAB the first index is 1.",
  asks=[[2, "F"], [3, "C"], [4, "s"]], runs=[dict(code=f"C = {mat([c])};\nF = find(C >= 50)\nC(F) = 0\ns = sum(C)", out=m2(c)) for c in C2]),
 dict(id="m-ponto", t="With and without the dot", ref="MATLAB sheet, question 1", tip="With the dot, it works element by element. Without it, it is a matrix product: row times column gives a number, column times row gives a matrix.",
  asks=[[2, "D"], [3, "E"], [4, "p"], [5, "M"]], runs=[dict(code=f"B = {mat([b])};\nD = B.^2\nE = B.*D\np = B*B'\nM = B'*B", out=m3(b)) for b in B3]),
 dict(id="m-ciclo", t="One row at a time", ref="Exam-style question", tip="G(i,:) is the whole of row i. One for loop that fills rows replaces the two loops you need in Python.",
  asks=[[1, "j"], [5, "G"], [6, "H"]], runs=[dict(code=f"j = {a}:{a + 2}\nG = zeros(3);\nfor i = 1:size(G,1)\n    G(i,:) = j*i;\nend\nH = G(2:3, [1 end])", out=m4([a, a + 1, a + 2])) for a in (2, 5)]),
]


MATLAB += [
 dict(id="m-indices", t="Indices and steps", ref="MATLAB sheet, question 4", tip="start:step:end only reaches the end if the steps land on it. X(end+1) adds a position to the vector.",
  asks=[[1, "X"], [2, "Y"], [3, "X"], [4, "Z"]], runs=[dict(code=f"X = {c}\nY = X(2:2:end)\nX(end+1) = 7\nZ = X([1 end 1])", out=m_index(x)) for c, x in (("10:-2:1", [10, 8, 6, 4, 2]), ("3:3:16", [3, 6, 9, 12, 15]))]),
 dict(id="m-cresce", t="The vector that grows", ref="Exam-style question", tip="Assigning to a position that does not exist makes the vector grow, and MATLAB fills the rest with zeros.",
  asks=[[2, "W"], [3, "W"], [4, "W"], [5, "T"]], runs=[dict(code=f"clear\nW({n}) = {v}\nW(1:2:5) = 4\nW(end) = []\nT = [W; 2*W]", out=m_grow(n, v)) for n, v in ((5, 9), (6, 3))]),
 dict(id="m-blocos", t="Building with blocks", ref="MATLAB sheet, question 11", tip="A space joins side by side and a semicolon joins below. The sizes have to fit.",
  asks=[[2, "B"], [3, "C"], [4, "D"], [5, "E"]], runs=[dict(code=f"A = {mat(a)};\nB = [A eye(2)]\nC = [B; ones(1,4)]\nD = C(2:3, 3:4)\nE = C(:,1)'", out=m_blocks(a)) for a in ([[5, 2], [3, 4]], [[-1, 6], [8, 0]])]),
 dict(id="m-maximos", t="Three different maxima", ref="Exam-style question", tip="max(A) gives the maximum of each column and max(A,[],2) of each row. But max(A,2) compares each element with the number 2.",
  asks=[[2, "c"], [3, "l"], [4, "P"], [5, "s"], [6, "t"]], runs=[dict(code=f"A = {mat(a)};\nc = max(A)\nl = max(A,[],2)\nP = max(A,2)\ns = sum(A,2)\nt = max(max(A))", out=m_max(a)) for a in ([[1, 8, 0], [5, 2, 6]], [[3, -4, 1], [0, 7, 9]])]),
 dict(id="m-logico", t="Choosing with conditions", ref="MATLAB sheet, question 4", tip="A comparison gives a vector of zeros and ones. Sum it to count elements, or use it as an index to pick them.",
  asks=[[2, "L"], [3, "n"], [4, "P"], [5, "X"]], runs=[dict(code=f"X = {mat([x])};\nL = X > 5\nn = sum(L)\nP = X(isprime(X))\nX(L & X < 10) = 0", out=m_mask(x)) for x in ([4, 7, 2, 9, 11, 6], [13, 5, 8, 10, 3, 7])]),
 dict(id="m-acumular", t="Keep every product", ref="MATLAB sheet, question 6", tip="V(k) = p stores the value of p on each pass. Subtracting V shifted by one position gives the successive differences.",
  asks=[[5, "V"], [6, "d"]], runs=[dict(code=f"p = 1; V = [];\nfor k = 1:{n}\n    p = p*k;\n    V(k) = p;\nend\nd = V(2:end) - V(1:end-1)", out=m_factorial(n)) for n in (4, 5)]),
 dict(id="m-enquanto", t="Stopping at the right time", ref="MATLAB sheet, question 10", tip="The loop stops only after storing the first term that reaches the limit. That term stays in the vector too.",
  asks=[[6, "a"], [7, "n"], [8, "k"]], runs=[dict(code=f"a = 1; n = 1;\nwhile a(n) < {q}\n    n = n + 1;\n    a(n) = a(n-1) + n^2;\nend\na\nn\nk = find(a > 10, 1)", out=m_while(q)) for q in (40, 14)]),
 dict(id="m-funcao", t="Inside and outside the function", ref="Exam-style question", tip="The function works on a copy. B receives the result, but A stays the same.",
  asks=[[2, "B"], [3, "d"], [4, "C"]], runs=[dict(code=f"A = {mat(a)};\nB = change(A)\nd = size(B)\nC = A(:,1)'\n\n% file change.m\nfunction X = change(X)\nfor i = 1:size(X,1)\n    id = find(X(i,:) < 0);\n    X(i,id) = i;\nend\nX = [X; sum(X)];\nend", out=m_function(a)) for a in ([[4, -3, 1], [-6, 2, -1]], [[-2, 5, 0], [3, -7, 8]])]),
]
MATLAB_ORDER = ["m-indices", "m-cresce", "m-colunas", "m-blocos", "m-maximos", "m-ponto", "m-find", "m-logico", "m-ciclo", "m-acumular", "m-enquanto", "m-funcao"]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    levels = []
    for lv in TRACE:
        runs = [trace(lv["code"], a) for a in lv.pop("runs")]
        levels.append(lv | {"m": "percorre", "runs": runs})
        log.info("%-18s %s questions", lv["id"], [sum("c" in s or s["ask"] for s in r["steps"]) for r in runs])
    for lv in COMPLETE:
        label, lv["ref"] = lv["ref"], lv.pop("ref_")
        done = complete(lv) | {"m": "completa", "ref": label}
        levels.append(done)
        log.info("%-18s %s", lv["id"], {k: r["steps"] for k, r in done["table"].items() if r.get("ok")})
    samples = {}
    for lv in BREAK:
        ref, inputs = lv.pop("ref_"), lv.pop("inputs")
        cases = [(a[0], outcome(lv["code"], a)[0], repr(ref(copy.deepcopy(a[0])))) for a in inputs]
        size = (lambda v: v) if lv["kind"] == "int" else len
        broken = min((v for v, got, want in cases if got != want), key=size)
        lv["min"], lv["win"] = size(broken), repr(broken)
        samples[lv["id"]] = cases
        levels.append(lv | {"m": "parte"})
        log.info("%-18s smallest: %s", lv["id"], lv["min"])
    levels += [lv | {"m": "matlab"} for lv in sorted(MATLAB, key=lambda lv: MATLAB_ORDER.index(lv["id"]))]

    html = (HERE / "template.html").read_text()
    (HERE / "index.html").write_text(html.replace("/*LEVELS*/[]", json.dumps(levels, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")))

    # "Parte" runs in the browser, so its JavaScript must agree with the Python shown to students.
    js = re.search(r"/\*BUGS\*/(.*?)/\*END\*/", html, re.S).group(1)
    check = js + """
const s=JSON.parse(require('fs').readFileSync(0,'utf8'));let n=0;
for(const id in s)for(const [v,got,want] of s[id]){n++;const [f,r]=BUGS[id],c=()=>Array.isArray(v)?[...v]:v;
if(py(f(c()))!==got||py(r(c()))!==want){console.error('MISMATCH',id,v,got,want,py(f(c())),py(r(c())));process.exit(1)}}
console.log(n+' cases: JavaScript = Python')"""
    out = subprocess.run(["node", "-e", check], input=json.dumps(samples), capture_output=True, text=True)
    log.info((out.stdout + out.stderr).strip())
    if out.returncode:
        sys.exit("The JavaScript in 'Break' does not match the Python.")


if __name__ == "__main__":
    main()
