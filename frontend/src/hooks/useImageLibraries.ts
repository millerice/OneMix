import { useCallback, useState } from "react";
import { toast } from "sonner";
import type { WhiteImageItem } from "@/types";
import { fetchImageAsFile } from "@/utils";

export type GeneratedMediaItem = {
  listIndex: number;
  displayIndex: number;
  jobId: string;
  imageUrl: string;
};

type UseImageLibrariesOptions = {
  headers: Record<string, string>;
  whiteImageItems: WhiteImageItem[];
  detailWhiteImageItems: WhiteImageItem[];
  generatedMainItems: GeneratedMediaItem[];
  generatedDetailItems: GeneratedMediaItem[];
  onAppendDetailFiles: (files: File[]) => void;
  onAppendVideoRefFiles: (files: File[]) => void;
  appendLog: (msg: string) => void;
};

export function useImageLibraries({
  headers,
  whiteImageItems,
  detailWhiteImageItems,
  generatedMainItems,
  generatedDetailItems,
  onAppendDetailFiles,
  onAppendVideoRefFiles,
  appendLog,
}: UseImageLibrariesOptions) {
  const [showMainImageLibrary, setShowMainImageLibrary] = useState(false);
  const [selectedMainImages, setSelectedMainImages] = useState<number[]>([]);
  const [activeImageTab, setActiveImageTab] = useState<"generated" | "uploaded">(
    "generated",
  );

  const [showDetailImageLibrary, setShowDetailImageLibrary] = useState(false);
  const [selectedDetailImages, setSelectedDetailImages] = useState<number[]>([]);
  const [activeDetailImageTab, setActiveDetailImageTab] = useState<
    "main" | "detail" | "uploaded"
  >("detail");

  const onOpenMainImageLibrary = useCallback(() => {
    setActiveImageTab("generated");
    setSelectedMainImages([]);
    setShowMainImageLibrary(true);
  }, []);

  const onCloseMainImageLibrary = useCallback(() => {
    setShowMainImageLibrary(false);
  }, []);

  const onMainImageTabGenerated = useCallback(() => {
    if (activeImageTab !== "generated") {
      setSelectedMainImages([]);
      setActiveImageTab("generated");
    }
  }, [activeImageTab]);

  const onMainImageTabUploaded = useCallback(() => {
    if (activeImageTab !== "uploaded") {
      setSelectedMainImages([]);
      setActiveImageTab("uploaded");
    }
  }, [activeImageTab]);

  const onToggleMainImageSelection = useCallback((index: number) => {
    setSelectedMainImages((prev) =>
      prev.includes(index) ? prev.filter((i) => i !== index) : [...prev, index],
    );
  }, []);

  const onConfirmMainImageLibrary = useCallback(async () => {
    try {
      if (activeImageTab === "generated") {
        const fetched = await Promise.all(
          selectedMainImages.map(async (index) => {
            const selected = generatedMainItems[index];
            if (!selected) return null;
            return fetchImageAsFile(
              selected.imageUrl,
              `generated_${selected.displayIndex}`,
              headers,
            );
          }),
        );
        onAppendDetailFiles(fetched.filter((f): f is File => f !== null));
      } else {
        const files = selectedMainImages
          .map((index) => whiteImageItems[index]?.file ?? null)
          .filter((f): f is File => f !== null);
        onAppendDetailFiles(files);
      }
    } catch (e) {
      appendLog(`从主图库添加参考图失败：${e}`);
      toast.error("添加参考图失败");
    }
    setSelectedMainImages([]);
    setShowMainImageLibrary(false);
  }, [
    activeImageTab,
    appendLog,
    generatedMainItems,
    headers,
    onAppendDetailFiles,
    selectedMainImages,
    whiteImageItems,
  ]);

  const onOpenDetailImageLibrary = useCallback(() => {
    setActiveDetailImageTab("detail");
    setSelectedDetailImages([]);
    setShowDetailImageLibrary(true);
  }, []);

  const onCloseDetailImageLibrary = useCallback(() => {
    setShowDetailImageLibrary(false);
  }, []);

  const onDetailImageTabChange = useCallback(
    (tab: "main" | "detail" | "uploaded") => {
      if (activeDetailImageTab !== tab) {
        setSelectedDetailImages([]);
        setActiveDetailImageTab(tab);
      }
    },
    [activeDetailImageTab],
  );

  const onToggleDetailImageSelection = useCallback((index: number) => {
    setSelectedDetailImages((prev) =>
      prev.includes(index) ? prev.filter((i) => i !== index) : [...prev, index],
    );
  }, []);

  const onConfirmDetailImageLibrary = useCallback(async () => {
    if (selectedDetailImages.length === 0) {
      setShowDetailImageLibrary(false);
      return;
    }
    try {
      if (activeDetailImageTab === "main" || activeDetailImageTab === "detail") {
        const source =
          activeDetailImageTab === "main"
            ? generatedMainItems
            : generatedDetailItems;
        const prefix = activeDetailImageTab === "main" ? "main" : "detail";
        const fetched = await Promise.all(
          selectedDetailImages.map(async (index) => {
            const selected = source[index];
            if (!selected) return null;
            return fetchImageAsFile(
              selected.imageUrl,
              `${prefix}_${selected.displayIndex}`,
              headers,
            );
          }),
        );
        onAppendVideoRefFiles(fetched.filter((f): f is File => f !== null));
      } else {
        const files = selectedDetailImages
          .map((index) => detailWhiteImageItems[index]?.file ?? null)
          .filter((f): f is File => f !== null);
        onAppendVideoRefFiles(files);
      }
    } catch (e) {
      appendLog(`从图库添加参考图失败：${e}`);
      toast.error("添加参考图失败");
    }
    setSelectedDetailImages([]);
    setShowDetailImageLibrary(false);
  }, [
    activeDetailImageTab,
    appendLog,
    detailWhiteImageItems,
    generatedDetailItems,
    generatedMainItems,
    headers,
    onAppendVideoRefFiles,
    selectedDetailImages,
  ]);

  return {
    showMainImageLibrary,
    selectedMainImages,
    activeImageTab,
    onOpenMainImageLibrary,
    onCloseMainImageLibrary,
    onMainImageTabGenerated,
    onMainImageTabUploaded,
    onToggleMainImageSelection,
    onConfirmMainImageLibrary,
    showDetailImageLibrary,
    selectedDetailImages,
    activeDetailImageTab,
    onOpenDetailImageLibrary,
    onCloseDetailImageLibrary,
    onDetailImageTabChange,
    onToggleDetailImageSelection,
    onConfirmDetailImageLibrary,
  };
}
