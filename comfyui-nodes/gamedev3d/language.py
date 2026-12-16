"""Hungarian help texts on the boxes and in the downloader, when language.txt of the kit says "hu" (menu L). The boxes themselves are translated in the workflows of the folder Magyar."""
import functools
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def _texts():
    folder = HERE
    while os.path.dirname(folder) != folder:
        folder = os.path.dirname(folder)
        choice = os.path.join(folder, "language.txt")
        if os.path.isfile(choice):
            with open(choice, encoding="utf-8-sig") as f:
                words = os.path.join(HERE, f"language_{f.read().strip().lower()[:2]}.json")
            if os.path.isfile(words):
                with open(words, encoding="utf-8") as f:
                    return json.load(f)
            break
    return {}


TEXTS = _texts()


def t(text, **values):
    text = TEXTS.get(text, text)
    return text.format(**values) if values else text


def translated(node):
    """The same node with its help texts in the chosen language."""
    original = node.define_schema.__func__

    @functools.wraps(original)
    def define_schema(cls):
        schema = original(cls)
        schema.description = t(schema.description)
        for x in schema.inputs:
            if x.tooltip:
                x.tooltip = t(x.tooltip)
        return schema

    node.define_schema = classmethod(define_schema)
    return node
