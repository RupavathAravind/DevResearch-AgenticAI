from dataclasses import dataclass

from app.services.code_parser import CodeNode
from app.services.repository_inspector import FileInfo


@dataclass
class CodeChunk:
    file_path: str
    language: str
    file_type: str
    node_type: str
    name: str | None
    start_line: int
    end_line: int
    content: str


class CodeChunker:
    """
    Converts semantic AST nodes into searchable code chunks.
    """

    def create_chunks(
        self,
        file_info: FileInfo,
        nodes: list[CodeNode],
    ) -> list[CodeChunk]:
        chunks: list[CodeChunk] = []

        for node in nodes:
            chunks.append(
                CodeChunk(
                    file_path=file_info.path,
                    language=file_info.language,
                    file_type=file_info.file_type,
                    node_type=self._normalize_node_type(
                        node.node_type
                    ),
                    name=node.name,
                    start_line=node.start_line,
                    end_line=node.end_line,
                    content=node.source_code,
                )
            )

        return chunks

    def _normalize_node_type(
        self,
        node_type: str,
    ) -> str:
        mapping = {
            "class_definition": "class",
            "function_definition": "function",
        }

        return mapping.get(
            node_type,
            node_type,
        )