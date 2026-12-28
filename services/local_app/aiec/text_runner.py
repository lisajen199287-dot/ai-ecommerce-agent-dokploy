"""Selling-point adapter for the shared pinned local text process interface."""
from .text_transport import PinnedTextProcess
from .store import Failure


class TextRunner(PinnedTextProcess):
    def run(self,value,check):
        from .selling_points import runtime_definition
        if value['model']['definition']!=runtime_definition():raise Failure(409,'固定文本模型实现已改变，未自动切换。','version_conflict')
        return super().run(value['text'],value['model']['definition'],check)
