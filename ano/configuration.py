"""Safe YAML input with duplicate-key errors and readable generated output."""

import yaml

from ano.exc import Abort


class _Loader(yaml.SafeLoader):
    def __init__(self, stream):
        super().__init__(stream)
        self._checked_mappings = set()

    def construct_object(self, node, deep=False):
        try:
            return super().construct_object(node, deep=deep)
        # PyYAML can raise ValueError for a bad date. Include its source location in the CLI error.
        except (ValueError, KeyError, AttributeError) as error:
            raise yaml.constructor.ConstructorError(
                None, None, f"Invalid {node.tag} value: {node.value!r}", node.start_mark
            ) from error

    def flatten_mapping(self, node):
        # Check each mapping before PyYAML merges inherited keys into it.
        # On a second visit, a valid override would look like a duplicate.
        if node in self._checked_mappings:
            return
        self._checked_mappings.add(node)
        seen = set()
        for key_node, _ in node.value:
            key = "<<" if key_node.tag == "tag:yaml.org,2002:merge" else self.construct_object(key_node)
            if not isinstance(key, str):
                raise yaml.constructor.ConstructorError(
                    None, None, "Configuration keys must be strings", key_node.start_mark
                )
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"Duplicate configuration key: {key}", key_node.start_mark
                )
            seen.add(key)
        super().flatten_mapping(node)


class _Dumper(yaml.SafeDumper):
    def represent_list(self, data):
        return self.represent_sequence(
            "tag:yaml.org,2002:seq", data,
            flow_style=all(isinstance(item, (str, int)) for item in data),
        )


_Dumper.add_representer(list, _Dumper.represent_list)


def load_yaml(path):
    try:
        with path.open(encoding="utf-8") as stream:
            return yaml.load(stream, Loader=_Loader)
    except (yaml.YAMLError, UnicodeError, RecursionError) as error:
        raise Abort(f"Invalid {path}: {error}") from error


def dump_yaml(data):
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)
