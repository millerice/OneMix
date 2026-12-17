import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { WhiteImageItem } from "@/types";

/**
 * 管理本地图片集合及其 Object URL 生命周期。
 * 使用 ref 跟踪最新列表，确保组件卸载时完整释放所有 Object URL，避免内存泄漏。
 */
export function useImageCollection() {
  const [items, setItems] = useState<WhiteImageItem[]>([]);
  const itemsRef = useRef<WhiteImageItem[]>([]);
  itemsRef.current = items;

  useEffect(() => {
    return () => {
      itemsRef.current.forEach((it) => URL.revokeObjectURL(it.url));
    };
  }, []);

  const files = useMemo(() => items.map((it) => it.file), [items]);

  const replaceAll = useCallback((fileList: FileList | null): File[] => {
    const nextFiles = fileList && fileList.length > 0 ? Array.from(fileList) : [];
    setItems((prev) => {
      prev.forEach((it) => URL.revokeObjectURL(it.url));
      return nextFiles.map((file) => ({ file, url: URL.createObjectURL(file) }));
    });
    return nextFiles;
  }, []);

  const appendFiles = useCallback((newFiles: File[]) => {
    if (!newFiles.length) return;
    const created = newFiles.map((file) => ({
      file,
      url: URL.createObjectURL(file),
    }));
    setItems((prev) => [...prev, ...created]);
  }, []);

  const removeAt = useCallback((index: number) => {
    setItems((prev) => {
      const target = prev[index];
      if (target) URL.revokeObjectURL(target.url);
      return prev.filter((_, i) => i !== index);
    });
  }, []);

  const replaceAt = useCallback((index: number, file: File | null) => {
    if (!file) return;
    const nextUrl = URL.createObjectURL(file);
    setItems((prev) => {
      const old = prev[index];
      if (!old) {
        URL.revokeObjectURL(nextUrl);
        return prev;
      }
      URL.revokeObjectURL(old.url);
      const next = [...prev];
      next[index] = { file, url: nextUrl };
      return next;
    });
  }, []);

  const refreshPreviewUrl = useCallback((index: number) => {
    setItems((prev) => {
      const item = prev[index];
      if (!item) return prev;
      URL.revokeObjectURL(item.url);
      const next = [...prev];
      next[index] = { file: item.file, url: URL.createObjectURL(item.file) };
      return next;
    });
  }, []);

  const clear = useCallback(() => {
    setItems((prev) => {
      prev.forEach((it) => URL.revokeObjectURL(it.url));
      return [];
    });
  }, []);

  return {
    files,
    items,
    replaceAll,
    appendFiles,
    removeAt,
    replaceAt,
    refreshPreviewUrl,
    clear,
  };
}
