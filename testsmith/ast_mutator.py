from __future__ import annotations

import ast
import copy
import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Mutant:
    mutant_id: str
    operator: str
    line: int
    description: str
    source: str
    split: str = "public"

    @property
    def id(self) -> str:
        return self.mutant_id

    @property
    def category(self) -> str:
        return self.operator


@dataclass
class MutationSet:
    normalized_source: str
    mutants: list[Mutant] = field(default_factory=list)


def normalize_source(source: str) -> str:
    tree = ast.parse(source)
    return ast.unparse(tree) + "\n"


def _is_docstring_expr(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for parent in ast.walk(tree):
        body = getattr(parent, "body", None)
        if isinstance(body, list) and body and _is_docstring_expr(body[0]):
            ids.add(id(body[0].value))
    return ids


_AOR_MAP: dict[type[ast.operator], list[tuple[str, ast.operator]]] = {
    ast.Add: [("sub", ast.Sub()), ("mult", ast.Mult()), ("div", ast.Div())],
    ast.Sub: [("add", ast.Add()), ("mult", ast.Mult())],
    ast.Mult: [("div", ast.Div()), ("add", ast.Add()), ("floordiv", ast.FloorDiv())],
    ast.Div: [("mult", ast.Mult()), ("floordiv", ast.FloorDiv())],
    ast.FloorDiv: [("div", ast.Div()), ("mod", ast.Mod())],
    ast.Mod: [("floordiv", ast.FloorDiv()), ("mult", ast.Mult())],
    ast.Pow: [("mult", ast.Mult())],
}

_ROR_MAP: dict[type[ast.cmpop], list[tuple[str, ast.cmpop]]] = {
    ast.Eq: [("neq", ast.NotEq())],
    ast.NotEq: [("eq", ast.Eq())],
    ast.Lt: [("lte", ast.LtE()), ("gt", ast.Gt()), ("gte", ast.GtE())],
    ast.LtE: [("lt", ast.Lt()), ("gt", ast.Gt())],
    ast.Gt: [("gte", ast.GtE()), ("lt", ast.Lt()), ("lte", ast.LtE())],
    ast.GtE: [("gt", ast.Gt()), ("lt", ast.Lt())],
    ast.In: [("not_in", ast.NotIn())],
    ast.NotIn: [("in", ast.In())],
    ast.Is: [("is_not", ast.IsNot())],
    ast.IsNot: [("is", ast.Is())],
}


def _candidate_replacements(node: ast.AST, doc_ids: set[int]) -> list[tuple[str, str, ast.AST]]:
    out: list[tuple[str, str, ast.AST]] = []

    if isinstance(node, ast.BinOp):
        for label, new_op in _AOR_MAP.get(type(node.op), []):
            clone = copy.copy(node)
            clone.op = new_op
            out.append(("AOR", f"AOR:{label}", clone))

    elif isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        for label, new_cmp in _ROR_MAP.get(type(node.ops[0]), []):
            clone = copy.copy(node)
            clone.ops = [new_cmp]
            out.append(("ROR", f"ROR:{label}", clone))

    elif isinstance(node, ast.BoolOp):
        new_op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        label = "and_to_or" if isinstance(node.op, ast.And) else "or_to_and"
        clone = copy.copy(node)
        clone.op = new_op
        out.append(("LCR", f"LCR:{label}", clone))

    elif isinstance(node, ast.If):
        clone = copy.copy(node)
        clone.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        out.append(("COND", "COND:negate_if", clone))
        if isinstance(node.test, ast.BoolOp):
            swapped = copy.copy(node.test)
            swapped.op = ast.Or() if isinstance(node.test.op, ast.And) else ast.And()
            c2 = copy.copy(node)
            c2.test = swapped
            out.append(("LCR", "LCR:if_boolop", c2))

    elif isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            out.append(("UOI", "UOI:drop_not", node.operand))
        elif isinstance(node.op, ast.USub) and isinstance(node.operand, (ast.Constant, ast.Name)):
            out.append(("UOI", "UOI:drop_neg", node.operand))
        elif isinstance(node.op, ast.UAdd):
            out.append(("UOI", "UOI:drop_pos", node.operand))

    elif isinstance(node, ast.Constant) and id(node) not in doc_ids:
        val = node.value
        if isinstance(val, bool):
            out.append(("CRP", "CRP:flip_bool", ast.Constant(value=not val)))
        elif isinstance(val, int) and not isinstance(val, bool):
            for label, new_val in [("zero", 0), ("inc", val + 1), ("dec", val - 1), ("neg", -val)]:
                if new_val != val:
                    out.append(("CRP", f"CRP:int_{label}", ast.Constant(value=new_val)))
        elif isinstance(val, float):
            for label, new_val in [("zero", 0.0), ("neg", -val), ("inc", val + 1.0)]:
                if new_val != val:
                    out.append(("CRP", f"CRP:float_{label}", ast.Constant(value=new_val)))
        elif isinstance(val, str):
            new_val = "" if val != "" else "mutated"
            out.append(("CRP", "CRP:str", ast.Constant(value=new_val)))

    elif isinstance(node, ast.Return):
        if node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                out.append(("RET", "RET:return_none", ast.Return(value=ast.Constant(value=None))))
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, bool):
                out.append(("RET", "RET:flip_bool", ast.Return(value=ast.Constant(value=not node.value.value))))

    elif isinstance(node, ast.Call):
        if node.args:
            c_drop = copy.copy(node)
            c_drop.args = node.args[:-1]
            out.append(("CALL", "CALL:drop_last_arg", c_drop))
        if len(node.args) >= 2:
            c_swap = copy.copy(node)
            swapped_args = list(node.args)
            swapped_args[0], swapped_args[1] = swapped_args[1], swapped_args[0]
            c_swap.args = swapped_args
            out.append(("CALL", "CALL:swap_first_two_args", c_swap))

    return out


class _SingleNodeReplacer(ast.NodeTransformer):
    def __init__(self, target_mut_idx: int, replacement: ast.AST) -> None:
        self.target_mut_idx = target_mut_idx
        self.replacement = replacement
        self.replaced = False

    def visit(self, node: ast.AST) -> ast.AST:
        if getattr(node, "_mut_idx", None) == self.target_mut_idx and not self.replaced:
            self.replaced = True
            return ast.copy_location(self.replacement, node)
        return self.generic_visit(node)


def generate_mutants(
    source: str,
    *,
    seed: int = 0,
    max_mutants: int | None = None,
) -> MutationSet:
    norm_src = normalize_source(source)
    base_tree = ast.parse(norm_src)
    doc_ids = _docstring_node_ids(base_tree)

    indexed_nodes: list[ast.AST] = []
    for idx, node in enumerate(ast.walk(base_tree)):
        node._mut_idx = idx
        indexed_nodes.append(node)

    seen_sources: set[str] = {norm_src}
    candidates: list[Mutant] = []

    for node in indexed_nodes:
        mut_idx = getattr(node, "_mut_idx")
        for op_family, label, repl in _candidate_replacements(node, doc_ids):
            tree_copy = copy.deepcopy(base_tree)
            replacer = _SingleNodeReplacer(mut_idx, repl)
            mutated_tree = replacer.visit(tree_copy)
            if not replacer.replaced:
                continue
            ast.fix_missing_locations(mutated_tree)
            try:
                mut_src = ast.unparse(mutated_tree) + "\n"
            except Exception:
                continue
            if mut_src in seen_sources:
                continue
            seen_sources.add(mut_src)
            line_no = getattr(node, "lineno", 1)
            candidates.append(
                Mutant(
                    mutant_id="",
                    operator=op_family,
                    line=line_no,
                    description=f"{label} at line {line_no}",
                    source=mut_src,
                )
            )

    rng = random.Random(seed)
    rng.shuffle(candidates)
    if max_mutants is not None:
        candidates = candidates[:max_mutants]

    candidates.sort(key=lambda m: (m.line, m.operator, m.description))
    split_indices = list(range(len(candidates)))
    rng.shuffle(split_indices)
    holdout_set = set(split_indices[len(split_indices) // 2 :])

    final_mutants: list[Mutant] = []
    for idx, m in enumerate(candidates, start=1):
        split = "holdout" if (idx - 1) in holdout_set else "public"
        prefix = "H" if split == "holdout" else "M"
        final_mutants.append(
            Mutant(
                mutant_id=f"{prefix}{idx:02d}-{m.operator}",
                operator=m.operator,
                line=m.line,
                description=m.description,
                source=m.source,
                split=split,
            )
        )

    return MutationSet(normalized_source=norm_src, mutants=final_mutants)
