import { useCallback, useState, type DragEvent } from "react";
import { useDragDrop } from "./useDragDrop";
import { useImageCollection } from "./useImageCollection";

type UseOcrModalOptions = {
  headers: Record<string, string>;
  setBusy: (busy: boolean) => void;
  onAppendText: (text: string) => void;
};

export function useOcrModal({ headers, setBusy, onAppendText }: UseOcrModalOptions) {
  const [showOcrModal, setShowOcrModal] = useState(false);
  const [ocrResult, setOcrResult] = useState("");
  const ocrCollection = useImageCollection();
  const ocrDrag = useDragDrop();

  const onOpenOcrModal = useCallback(() => setShowOcrModal(true), []);
  const onCloseOcrModal = useCallback(() => setShowOcrModal(false), []);

  const onOcrDrop = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      ocrDrag.setIsDragOver(false);
      if (e.dataTransfer.files) {
        const files = Array.from(e.dataTransfer.files).filter((f) =>
          f.type.startsWith("image/"),
        );
        ocrCollection.appendFiles(files);
      }
    },
    [ocrCollection, ocrDrag],
  );

  const onOcrFileInputChange = useCallback(
    (fileList: FileList | null) => {
      ocrCollection.appendFiles(Array.from(fileList || []));
    },
    [ocrCollection],
  );

  const onOcrRecognize = useCallback(async () => {
    setBusy(true);
    try {
      const chunks: string[] = [];
      for (const file of ocrCollection.files) {
        const formData = new FormData();
        formData.append("image", file);
        const r = await fetch("/api/ocr", {
          method: "POST",
          headers,
          body: formData,
        });
        if (!r.ok) {
          throw new Error((await r.text()) || "OCR failed");
        }
        const data = (await r.json()) as { text?: string };
        const text = (data.text || "").trim();
        if (text) chunks.push(text);
      }
      setOcrResult(chunks.join("\n\n"));
    } catch (err) {
      console.error("OCR error:", err);
      setOcrResult(
        `OCR识别失败：${err instanceof Error ? err.message : String(err)}`,
      );
    } finally {
      setBusy(false);
    }
  }, [headers, ocrCollection.files, setBusy]);

  const onConfirmOcr = useCallback(() => {
    const next = ocrResult.trim();
    if (next) onAppendText(next);
    setShowOcrModal(false);
    ocrCollection.clear();
    setOcrResult("");
  }, [ocrCollection, ocrResult, onAppendText]);

  return {
    showOcrModal,
    ocrImages: ocrCollection.files,
    ocrImageItems: ocrCollection.items,
    ocrResult,
    setOcrResult,
    isOcrDragOver: ocrDrag.isDragOver,
    onOpenOcrModal,
    onCloseOcrModal,
    onOcrDragEnter: ocrDrag.onDragEnter,
    onOcrDragOver: ocrDrag.onDragOver,
    onOcrDragLeave: ocrDrag.onDragLeave,
    onOcrDrop,
    onOcrFileInputChange,
    onRemoveOcrImageAt: ocrCollection.removeAt,
    onOcrRecognize,
    onConfirmOcr,
  };
}
