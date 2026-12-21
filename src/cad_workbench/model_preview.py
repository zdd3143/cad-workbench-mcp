"""Vector previews. Use a window for content, or a linework overview for large files."""

from ezdxf.addons.drawing import pymupdf


class BatchRenderer(pymupdf.PyMuPdfRenderBackend):
    """Flush small content streams so large models never build a single enormous string."""

    pending = 0

    def flush_batch(self, shape):
        self.pending += 1
        if self.pending >= 500:
            shape.commit()
            self.pending = 0

    def finish_line(self, shape, properties, close):
        super().finish_line(shape, properties, close)
        self.flush_batch(shape)

    def finish_filling(self, shape, properties):
        super().finish_filling(shape, properties)
        self.flush_batch(shape)


class BatchPDF(pymupdf.PyMuPdfBackend):
    @staticmethod
    def make_backend(page, settings):
        return BatchRenderer(page, settings)
