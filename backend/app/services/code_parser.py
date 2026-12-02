from dataclasses import dataclass


@dataclass
class CodeNode:
    node_type: str
    name: str | None
    start_line: int
    end_line: int
    start_column: int
    end_column: int
    source_code: str


class CodeParser:
    """
    Parses source code and extracts semantic code units.
    """

    SEMANTIC_NODE_TYPES = {
        "class_definition",
        "function_definition",
    }

    def __init__(self):
        # Imported here so the rest of the app can load without tree-sitter.
        import tree_sitter_python
        from tree_sitter import Language, Parser

        python_language = Language(
            tree_sitter_python.language()
        )

        self.parser = Parser(
            python_language
        )

    def parse(
        self,
        content: str,
        language: str,
    ) -> list[CodeNode]:
        if not content.strip():
            return []

        if language != "python":
            raise ValueError(
                f"Unsupported language: {language}"
            )

        tree = self.parser.parse(
            content.encode("utf-8")
        )

        nodes: list[CodeNode] = []

        self._walk_tree(
            tree.root_node,
            content,
            nodes,
        )

        return nodes

    def _walk_tree(
        self,
        node,
        content: str,
        nodes: list[CodeNode],
    ) -> None:
        if node.type in self.SEMANTIC_NODE_TYPES:
            # Include decorators (e.g. @app.get) in the chunk.
            span = node
            if node.parent is not None and node.parent.type == "decorated_definition":
                span = node.parent

            nodes.append(
                CodeNode(
                    node_type=node.type,
                    name=self._extract_name(node, content),
                    start_line=span.start_point[0] + 1,
                    end_line=span.end_point[0] + 1,
                    start_column=span.start_point[1],
                    end_column=span.end_point[1],
                    source_code=self._extract_source(span, content),
                )
            )

        for child in node.children:
            self._walk_tree(
                child,
                content,
                nodes,
            )

    def _extract_name(
        self,
        node,
        content: str,
    ) -> str | None:
        for child in node.named_children:
            if child.type in {
                "identifier",
                "type_identifier",
                "property_identifier",
            }:
                return self._node_text(
                    child,
                    content,
                )

        return None

    def _extract_source(
        self,
        node,
        content: str,
    ) -> str:
        return self._node_text(
            node,
            content,
        )

    def _node_text(
        self,
        node,
        content: str,
    ) -> str:
        source_bytes = content.encode("utf-8")

        try:
            return source_bytes[
                node.start_byte:node.end_byte
            ].decode("utf-8")
        except UnicodeDecodeError:
            return ""