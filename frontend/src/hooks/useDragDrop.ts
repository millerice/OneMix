import { useCallback, useState, type DragEvent } from "react";

/** 通用拖拽高亮状态与 DragEnter/DragOver/DragLeave 处理器。 */
export function useDragDrop() {
  const [isDragOver, setIsDragOver] = useState(false);

  const onDragEnter = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragOver(true);
  }, []);

  const onDragOver = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      e.preventDefault();
      if (!isDragOver) setIsDragOver(true);
    },
    [isDragOver],
  );

  const onDragLeave = useCallback((e: DragEvent<HTMLDivElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDragOver(false);
    }
  }, []);

  return {
    isDragOver,
    setIsDragOver,
    onDragEnter,
    onDragOver,
    onDragLeave,
  };
}
