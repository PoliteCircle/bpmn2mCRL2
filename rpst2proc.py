import re
from typing import List, Set, Union


class Level:
    def __init__(self, type_: str, exprs: List[str] = None):
        self.type = type_
        self.exprs = exprs if exprs else []

    def __str__(self):
        if self.type == "leaf":
            return self.exprs[0]
        # 修复嵌套问题，确保优先级
        if self.type == "+":
            return f"({'+'.join(self.exprs)})"
        if self.type == ".":
            return f"({'.'.join(self.exprs)})"
        return f"({', '.join(self.exprs)})"


def convert_to_mcrl2(name, structure: str) -> str:
    # 提取动作 (actions)
    actions = extract_actions(structure)

    # 解析表达式
    subprocess_body = parse_expression(structure)
    process_body = str(subprocess_body)

    # 构建 mCRL2 代码
    actions_decl = f"act {', '.join(actions)};"
    process_decl = f"proc {name} = {process_body};"
    init_decl = "init " + name + ";"

    return f"{actions_decl}\n{process_decl}\n{init_decl}"


def extract_actions(structure: str) -> Set[str]:
    # 提取所有动作
    actions = set()
    pattern = re.compile(r"[^,()+|.]+")  # 匹配非符号字符
    matches = pattern.findall(structure)
    actions.update(matches)
    return sorted(actions)

# 将一个rpst转换为一个mCRL2进程
def parse_expression(expr: str) -> Level:
    # 解析 `+(...)`
    if expr.startswith("+"):
        inside = expr[2:-1]
        exprs = split_expression(inside, ',')
        levelparsed = [str(parse_expression(e)) for e in exprs]
        return Level("+", levelparsed)
    # 解析 `.(...)`
    if expr.startswith("."):
        inside = expr[2:-1]
        exprs = split_expression(inside, ',')
        levelparsed = [str(parse_expression(e)) for e in exprs]
        return Level(".", levelparsed)
    # 解析 `|(...)`
    if expr.startswith("|"):
        inside = expr[2:-1]
        elements = split_expression(inside, ',')
        exprs = [parse_expression(e) for e in elements]
        interleave_exprs = []
        for l in exprs:
            if l.type == ".":
                interleave_exprs.append(l.exprs)
            else:
                interleave_exprs.append([str(l)])
        result = set()
        interleave(interleave_exprs, [], result)
        return Level("+", list(result))
    # 直接返回叶子节点
    return Level("leaf", [expr])


def interleave(lists: List[List[str]], current: List[str], result: Set[str]) -> None:
    # 检查是否所有列表为空
    all_empty = all(len(lst) == 0 for lst in lists)
    if all_empty:
        result.add(".".join(current))
        return

    # 递归处理交替
    for i in range(len(lists)):
        if lists[i]:
            new_lists = [lst[:] if idx != i else lst[1:] for idx, lst in enumerate(lists)]
            interleave(new_lists, current + [lists[i][0]], result)


def split_expression(expr: str, separator: str) -> List[str]:
    result = []
    start = 0
    while start < len(expr):
        index = find_main_separator(expr[start:], separator)
        if index == -1:
            result.append(expr[start:].strip())
            break
        result.append(expr[start:start + index].strip())
        start += index + 1
    return result


def find_main_separator(expr: str, separator: str) -> int:
    depth = 0
    for i, ch in enumerate(expr):
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        elif ch == separator and depth == 0:
            return i
    return -1


# 示例调用
if __name__ == "__main__":
    # 示例输入表达式
    input_expr = ".(A,+(C,.(B,|(E,D))),F)"
    mcrl2_code = convert_to_mcrl2("P", input_expr)
    print(mcrl2_code)
