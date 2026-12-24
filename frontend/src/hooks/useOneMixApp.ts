import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import mammoth from "mammoth";
import type {
  SlotRow,
  ServerSettings,
  ExtractResponse,
  JobResultItem,
  JobState,
  ResultRefMap,
  KeyJson,
  ArkSeedreamModel,
  DashScopeQwenImageModel,
} from "@/types";
import {
  MAIN_PLAN_TEMPLATE,
  DETAIL_PLAN_TEMPLATE,
  VIDEO_PLAN_TEMPLATE,
  STRATEGY_GROUPS,
  VIDEO_STRATEGY_GROUPS,
  DEFAULT_STRATEGY,
  DEFAULT_VIDEO_STRATEGY,
  clampSlotImageSize,
  mergeSyncedModelsIntoGroups,
} from "@/constants";
import {
  splitCompetitorSummary,
  normalizedRefWhiteIndex,
  downloadAuthenticatedFile,
  downloadAuthenticatedPost,
  fetchImageAsFile,
} from "@/utils";
import { toast } from "sonner";
import type { ResultThumbItem } from "@/components/images/ResultThumbGrid";
import { useApiKeys } from "@/hooks/useApiKeys";
import { useDragDrop } from "@/hooks/useDragDrop";
import { useImageCollection } from "@/hooks/useImageCollection";
import { useOcrModal } from "@/hooks/useOcrModal";
import {
  useImageLibraries,
  type GeneratedMediaItem,
} from "@/hooks/useImageLibraries";

function createResultDragStart(prefix: string, ext: string) {
  return (e: DragEvent<HTMLElement>, imageUrl: string, displayIndex: number) => {
    e.dataTransfer.setData("text/plain", imageUrl);
    e.dataTransfer.setData("text/onemix-result-url", imageUrl);
    e.dataTransfer.setData("text/onemix-result-name", `${prefix}_${displayIndex}.${ext}`);
  };
}

function isDigitsOnly(value: string): boolean {
  return /^\d+$/.test(value);
}

function reindexSlots(rows: SlotRow[]): SlotRow[] {
  return rows.map((row, idx) => ({ ...row, list_index: idx }));
}

function withSlotImageDefaults(row: SlotRow, strategy: string): SlotRow {
  const clamped = clampSlotImageSize(strategy, row.aspect_ratio, row.resolution, {
    kind: row.kind,
  });
  return {
    ...row,
    aspect_ratio: clamped.aspect_ratio,
    resolution: clamped.resolution,
  };
}

export function useOneMixApp() {
  const {
    accessToken,
    setAccessToken,
    apiKey,
    setApiKey,
    arkKey,
    setArkKey,
    gptImageKey,
    setGptImageKey,
    headers,
  } = useApiKeys();
  const [accessTokenInput, setAccessTokenInput] = useState(accessToken);
  const [authRequired, setAuthRequired] = useState(false);
  const [authenticated, setAuthenticated] = useState(true);
  const authPromptedRef = useRef(false);

  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [nMain, setNMain] = useState(1);
  const [nDetail, setNDetail] = useState(4);
  const [nVideo, setNVideo] = useState(2);
  const [nMainInput, setNMainInput] = useState("1");
  const [nDetailInput, setNDetailInput] = useState("4");
  const [nVideoInput, setNVideoInput] = useState("2");
  const [strategy, setStrategy] = useState(DEFAULT_STRATEGY);
  const [videoStrategy, setVideoStrategy] = useState(DEFAULT_VIDEO_STRATEGY);
  const [arkSyncedModels, setArkSyncedModels] = useState<ArkSeedreamModel[]>(
    [],
  );
  const [qwenSyncedModels, setQwenSyncedModels] = useState<
    DashScopeQwenImageModel[]
  >([]);
  const [syncingStrategies, setSyncingStrategies] = useState(false);
  const strategyGroups = useMemo(
    () =>
      mergeSyncedModelsIntoGroups(
        STRATEGY_GROUPS,
        arkSyncedModels,
        qwenSyncedModels,
      ),
    [arkSyncedModels, qwenSyncedModels],
  );

  const [mergedText, setMergedText] = useState("");
  const [keyJson, setKeyJson] = useState<KeyJson | null>(null);

  const whiteCol = useImageCollection();
  const detailCol = useImageCollection();
  const videoCol = useImageCollection();
  const whiteFiles = whiteCol.files;
  const whiteImageItems = whiteCol.items;
  const detailWhiteFiles = detailCol.files;
  const detailWhiteImageItems = detailCol.items;
  const videoRefFiles = videoCol.files;
  const videoRefImageItems = videoCol.items;
  const [whiteViewDescs, setWhiteViewDescs] = useState<string[]>([]);
  const [previewImageUrl, setPreviewImageUrl] = useState<string | null>(null);
  const [previewImageName, setPreviewImageName] = useState("");
  const [slots, setSlots] = useState<SlotRow[]>([]);

  const [log, setLog] = useState("");
  const [busy, setBusy] = useState(false);
  const [mainJob, setMainJob] = useState<JobState>({
    jobId: null,
    status: "",
    progress: { p: 0, t: 0 },
    results: [],
  });
  const [detailJob, setDetailJob] = useState<JobState>({
    jobId: null,
    status: "",
    progress: { p: 0, t: 0 },
    results: [],
  });
  const [videoJob, setVideoJob] = useState<JobState>({
    jobId: null,
    status: "",
    progress: { p: 0, t: 0 },
    results: [],
  });
  const [mainResultRefs, setMainResultRefs] = useState<ResultRefMap>({});
  const [detailResultRefs, setDetailResultRefs] = useState<ResultRefMap>({});
  const [videoResultRefs, setVideoResultRefs] = useState<ResultRefMap>({});
  const [activePlanKind, setActivePlanKind] = useState<
    "main" | "detail" | "video" | null
  >(null);
  const [collapseMainPanel, setCollapseMainPanel] = useState(false);
  const [collapseDetailPanel, setCollapseDetailPanel] = useState(false);
  const [collapseVideoPanel, setCollapseVideoPanel] = useState(false);
  const [serverSettings, setServerSettings] = useState<ServerSettings | null>(
    null,
  );
  const step2Drag = useDragDrop();
  const step3Drag = useDragDrop();
  const step4Drag = useDragDrop();
  const [showSettings, setShowSettings] = useState(false);
  const [showLog, setShowLog] = useState(false);
  const [resultViewMode, setResultViewMode] = useState<"structured" | "json">(
    "structured",
  );
  const [currentStep, setCurrentStep] = useState(1);
  const [editingKey, setEditingKey] = useState<
    "access_token" | "dashscope" | "ark" | "gpt_image" | null
  >(null);

  const notify = useCallback((s: string) => {
    toast.warning(s);
  }, []);

  const appendLog = useCallback(
    (s: string) => {
      setLog((prev) => (prev + s + "\n").slice(-10000));
      if (s.includes("请先") || s.includes("失败") || s.includes("错误")) {
        notify(s);
      }
    },
    [notify],
  );

  const loadServerSettings = useCallback(
    async (tokenOverride?: string): Promise<boolean> => {
      const effectiveToken = (
        tokenOverride !== undefined ? tokenOverride : accessToken
      ).trim();
      const authHeaders: Record<string, string> = effectiveToken
        ? { "X-OneMix-Token": effectiveToken }
        : {};
      try {
        const statusResp = await fetch("/api/auth/status", {
          headers: authHeaders,
        });
        if (statusResp.ok) {
          const st = (await statusResp.json()) as {
            auth_required: boolean;
            authenticated: boolean;
          };
          setAuthRequired(!!st.auth_required);
          setAuthenticated(!!st.authenticated);
          if (st.auth_required && !st.authenticated) {
            setServerSettings(null);
            if (!authPromptedRef.current) {
              authPromptedRef.current = true;
              setEditingKey("access_token");
              setShowSettings(true);
              toast.warning("服务端已启用访问鉴权，请在设置中填写访问令牌");
            }
            return false;
          }
        }
        const r = await fetch("/api/settings", { headers: authHeaders });
        if (r.status === 401) {
          setAuthRequired(true);
          setAuthenticated(false);
          setServerSettings(null);
          return false;
        }
        if (!r.ok) throw new Error(await r.text());
        const j = (await r.json()) as ServerSettings;
        setServerSettings(j);
        setAuthenticated(true);
        return true;
      } catch (err) {
        console.error("Failed to load server settings:", err);
        setServerSettings(null);
        return false;
      }
    },
    [accessToken],
  );

  const pollAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    void loadServerSettings();
  }, [loadServerSettings]);

  useEffect(() => {
    return () => {
      pollAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    const len = whiteImageItems.length;
    if (!len) return;
    setSlots((prev) => {
      let changed = false;
      const next = prev.map((s) => {
        const clamped = normalizedRefWhiteIndex(s.ref_white_index, len);
        if (clamped !== s.ref_white_index) {
          changed = true;
          return { ...s, ref_white_index: clamped };
        }
        return s;
      });
      return changed ? next : prev;
    });
  }, [whiteImageItems.length]);

  const runJson = async (url: string, init: RequestInit) => {
    const r = await fetch(url, {
      ...init,
      headers: { ...headers, ...init.headers },
    });
    if (!r.ok) {
      throw new Error((await r.text()) || r.statusText);
    }
    return r.json();
  };

  const onAddTextFiles = useCallback(async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    const blocks: string[] = [];
    for (const f of files) {
      try {
        let txt = "";
        if (f.name.endsWith(".docx")) {
          const result = await mammoth.extractRawText({
            arrayBuffer: await f.arrayBuffer(),
          });
          txt = result.value.trim();
        } else {
          txt = (await f.text()).trim();
        }
        if (txt) blocks.push(`## 文件: ${f.name}\n${txt}`);
      } catch (e) {
        appendLog(`读取文本文件失败 ${f.name}: ${e}`);
      }
    }
    if (blocks.length > 0) {
      setMergedText((prev) =>
        [prev.trim(), ...blocks].filter(Boolean).join("\n\n"),
      );
      appendLog(`已导入 ${blocks.length} 个文本文件到合并文本。`);
    }
  }, [appendLog]);

  const onUploadTextFilesClick = useCallback(() => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    input.accept = ".txt,.md,.csv,.json,.log,.docx";
    input.onchange = (e) =>
      void onAddTextFiles((e.target as HTMLInputElement).files);
    input.click();
  }, [onAddTextFiles]);

  const onSelectWhiteFiles = useCallback(
    (fileList: FileList | null) => {
      const files = whiteCol.replaceAll(fileList);
      setWhiteViewDescs((prev) => files.map((_, i) => prev[i] ?? ""));
    },
    [whiteCol],
  );

  const onSelectDetailWhiteFiles = useCallback(
    (fileList: FileList | null) => {
      detailCol.replaceAll(fileList);
    },
    [detailCol],
  );

  const onSelectVideoRefFiles = useCallback(
    (fileList: FileList | null) => {
      videoCol.replaceAll(fileList);
    },
    [videoCol],
  );

  const onRemoveWhiteFileAt = useCallback(
    (index: number) => {
      whiteCol.removeAt(index);
      setWhiteViewDescs((prev) => prev.filter((_, i) => i !== index));
    },
    [whiteCol],
  );

  const onReplaceWhiteFileAt = whiteCol.replaceAt;
  const onRemoveDetailWhiteAt = detailCol.removeAt;
  const onReplaceDetailWhiteAt = detailCol.replaceAt;
  const onRemoveVideoRefAt = videoCol.removeAt;
  const onReplaceVideoRefAt = videoCol.replaceAt;
  const refreshWhitePreviewUrl = whiteCol.refreshPreviewUrl;
  const refreshDetailPreviewUrl = detailCol.refreshPreviewUrl;
  const refreshVideoRefPreviewUrl = videoCol.refreshPreviewUrl;

  const resolveRefFiles = useCallback(
    (kind: "main" | "detail" | "video"): File[] => {
      if (kind === "main") return whiteFiles;
      if (kind === "detail") {
        return detailWhiteFiles.length > 0 ? detailWhiteFiles : whiteFiles;
      }
      if (videoRefFiles.length > 0) return videoRefFiles;
      if (detailWhiteFiles.length > 0) return detailWhiteFiles;
      return whiteFiles;
    },
    [detailWhiteFiles, videoRefFiles, whiteFiles],
  );

  const addGeneratedImageToWhites = useCallback(
    async (target: "main" | "detail", imageUrl: string, imageName: string) => {
      const existingFiles = target === "main" ? whiteFiles : detailWhiteFiles;
      const isDuplicate = (file: File) =>
        existingFiles.some(
          (existing) =>
            existing.name === file.name && existing.size === file.size,
        );
      try {
        const file = await fetchImageAsFile(imageUrl, imageName, headers);
        if (isDuplicate(file)) {
          appendLog(
            `已跳过重复图片（同名同大小）：${file.name}，未重复添加到${target === "main" ? "主图" : "详情图"}白底区。`,
          );
          return;
        }
        if (target === "main") {
          whiteCol.appendFiles([file]);
          setWhiteViewDescs((prev) => [...prev, ""]);
        } else {
          detailCol.appendFiles([file]);
        }
        appendLog(
          `已将生成图加入${target === "main" ? "主图" : "详情图"}白底图：${file.name}`,
        );
      } catch (err) {
        appendLog(`加入白底图失败：${err}`);
      }
    },
    [appendLog, detailCol, detailWhiteFiles, headers, whiteCol, whiteFiles],
  );

  const onDropToWhites = useCallback(
    async (
      e: DragEvent<HTMLDivElement>,
      target: "main" | "detail" | "video",
    ) => {
      e.preventDefault();
      if (target === "main") step2Drag.setIsDragOver(false);
      else if (target === "detail") step3Drag.setIsDragOver(false);
      else step4Drag.setIsDragOver(false);

      const zoneLabel =
        target === "main" ? "主图" : target === "detail" ? "详情图" : "视频参考";
      const targetCol =
        target === "main" ? whiteCol : target === "detail" ? detailCol : videoCol;
      const existingFiles = targetCol.files;
      const isDuplicate = (file: File) =>
        existingFiles.some(
          (existing) =>
            existing.name === file.name && existing.size === file.size,
        );
      const appendFiles = (files: File[]) => {
        targetCol.appendFiles(files);
        if (target === "main") {
          setWhiteViewDescs((prev) => [...prev, ...files.map(() => "")]);
        }
      };

      const droppedFiles = Array.from(e.dataTransfer.files || []).filter((f) =>
        f.type.startsWith("image/"),
      );
      if (droppedFiles.length > 0) {
        const uniqueFiles = droppedFiles.filter((file) => !isDuplicate(file));
        const skippedCount = droppedFiles.length - uniqueFiles.length;
        if (!uniqueFiles.length) {
          appendLog(
            `拖拽图片已全部存在（同名同大小），未添加到${zoneLabel}区。`,
          );
          return;
        }
        appendFiles(uniqueFiles);
        appendLog(
          `已通过拖拽添加 ${uniqueFiles.length} 张图片到${zoneLabel}区。${skippedCount > 0 ? `（跳过重复 ${skippedCount} 张）` : ""}`,
        );
        return;
      }

      const imageUrl =
        e.dataTransfer.getData("text/onemix-result-url") ||
        e.dataTransfer.getData("text/plain");
      if (!imageUrl) return;
      const imageName =
        e.dataTransfer.getData("text/onemix-result-name") ||
        `generated_${Date.now()}.jpg`;
      try {
        const file = await fetchImageAsFile(imageUrl, imageName, headers);
        if (isDuplicate(file)) {
          appendLog(
            `已跳过重复图片（同名同大小）：${file.name}，未重复添加到${zoneLabel}区。`,
          );
          return;
        }
        appendFiles([file]);
        appendLog(`已将生成图拖拽加入${zoneLabel}：${file.name}`);
      } catch (err) {
        appendLog(`拖拽加入失败：${err}`);
      }
    },
    [appendLog, detailCol, headers, step2Drag, step3Drag, step4Drag, videoCol, whiteCol],
  );

  const onExtractKeyInfo = async () => {
    if (!mergedText.trim()) {
      appendLog("请先补全「合并文本（可编辑）」，再提取关键信息。");
      return;
    }
    if (!serverSettings) {
      appendLog("正在加载服务器设置，请稍候...");
      return;
    }
    if (!serverSettings.has_dashscope_key && !serverSettings.has_ark_key) {
      appendLog(
        "请先在右上角设置中配置API Key（阿里百炼或即梦ARK），再提取关键信息。",
      );
      return;
    }
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append(
        "files",
        new File([mergedText], "merged_text.txt", { type: "text/plain" }),
      );
      const r = await fetch("/api/extract/key-info", {
        method: "POST",
        headers,
        body: fd,
      });
      if (!r.ok) throw new Error(await r.text());
      const j = (await r.json()) as ExtractResponse;
      setKeyJson(j.extracted_json as KeyJson);
      const base =
        (j.extracted_json["商品基础身份"] as
          | Record<string, unknown>
          | undefined) ?? {};
      const productName = String(
        base["商品全称"] ?? base["商品名称"] ?? "",
      ).trim();
      if (productName) setName(productName);
      setDesc(j.merged_text);
      appendLog("关键信息提取完成。");
    } catch (e) {
      appendLog(`关键信息提取失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const buildUserRequirements = (target: "main" | "detail" | "video") => {
    const keyInfo = keyJson
      ? JSON.stringify(keyJson, null, 2)
      : "（未提取到商品详细信息）";
  const refFiles = resolveRefFiles(target);
    const whiteDesc = refFiles.length
      ? refFiles.map((f, i) => `图${i + 1}：${f.name}`).join("；")
      : "（未上传）";
    const targetCount =
      target === "main" ? nMain : target === "detail" ? nDetail : nVideo;
    const countLabel =
      target === "main"
        ? "主图"
        : target === "detail"
          ? "详情图"
          : "视频";
    return [
      `商品详细信息(JSON)：\n${keyInfo}`,
      `参考图数量：${refFiles.length}`,
      `参考图描述：${whiteDesc}`,
      `要求生成${countLabel}数量：${targetCount}`,
      "特殊要求：无",
    ].join("\n");
  };

  const onPlanByKind = async (target: "main" | "detail" | "video") => {
    if (!name.trim()) {
      appendLog("请先完成步骤一提取，或手动填写商品名称。");
      return;
    }
    const planWhites = resolveRefFiles(target);
    if (!planWhites.length) {
      appendLog(
        target === "video"
          ? "请至少选用一张详情图作为视频参考（首帧）。\n"
          : "请至少上传一张白底商品图（将结合参考图生成提示词）。\n",
      );
      return;
    }
    setActivePlanKind(target);
    setBusy(true);
    try {
      const { base, comp } = splitCompetitorSummary(desc);
      const planStrategy = target === "video" ? videoStrategy : strategy;
      const fd = new FormData();
      fd.append(
        "plan",
        JSON.stringify({
          product_name: name.trim(),
          product_desc: base,
          competitor_summary: comp,
          n_main: target === "main" ? nMain : 0,
          n_detail: target === "detail" ? nDetail : 0,
          n_video: target === "video" ? nVideo : 0,
          strategy: planStrategy,
          n_white_images: Math.max(1, planWhites.length),
          custom_template:
            target === "main"
              ? MAIN_PLAN_TEMPLATE
              : target === "detail"
                ? DETAIL_PLAN_TEMPLATE
                : VIDEO_PLAN_TEMPLATE,
          user_requirements: buildUserRequirements(target),
        }),
      );
      planWhites.forEach((f) => fd.append("whites", f));
      const j = await runJson("/api/plan/slots", {
        method: "POST",
        body: fd,
      });
      const raw = ((j as { slots: SlotRow[] }).slots || []).map((s) =>
        withSlotImageDefaults(s, planStrategy),
      );
      setSlots((prev) => {
        const keep = prev.filter((s) => s.kind !== target);
        return reindexSlots([...keep, ...raw]);
      });
      const label =
        target === "main" ? "主图" : target === "detail" ? "详情图" : "视频";
      appendLog(
        `已结合 ${planWhites.length} 张参考图生成${label} ${raw.length} 个提示词（qwen3-vl-plus）。`,
      );
    } catch (e) {
      const label =
        target === "main" ? "主图" : target === "detail" ? "详情图" : "视频";
      appendLog(`生成${label}失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const updateSlotPrompt = (listIndex: number, prompt: string) => {
    setSlots((prev) =>
      prev.map((s) => (s.list_index === listIndex ? { ...s, prompt } : s)),
    );
  };

  const updateSlotRef = (listIndex: number, ref_white_index: number) => {
    setSlots((prev) =>
      prev.map((s) =>
        s.list_index === listIndex ? { ...s, ref_white_index } : s,
      ),
    );
  };

  const updateSlotAspect = (listIndex: number, aspect_ratio: string) => {
    setSlots((prev) =>
      prev.map((s) =>
        s.list_index === listIndex ? { ...s, aspect_ratio } : s,
      ),
    );
  };

  const updateSlotResolution = (listIndex: number, resolution: string) => {
    setSlots((prev) =>
      prev.map((s) => {
        if (s.list_index !== listIndex) return s;
        const useStrategy = s.kind === "video" ? videoStrategy : strategy;
        const clamped = clampSlotImageSize(useStrategy, s.aspect_ratio, resolution, {
          kind: s.kind,
        });
        return {
          ...s,
          resolution: clamped.resolution,
          aspect_ratio: clamped.aspect_ratio,
        };
      }),
    );
  };

  const batchUpdateSlotImageSize = (
    kind: "main" | "detail" | "video",
    aspect_ratio: string,
    resolution: string,
  ) => {
    const useStrategy = kind === "video" ? videoStrategy : strategy;
    const clamped = clampSlotImageSize(useStrategy, aspect_ratio, resolution, {
      kind,
    });
    setSlots((prev) =>
      prev.map((s) =>
        s.kind === kind
          ? {
              ...s,
              aspect_ratio: clamped.aspect_ratio,
              resolution: clamped.resolution,
            }
          : s,
      ),
    );
  };

  const setStrategyAndClampSlots = (next: string) => {
    setStrategy(next);
    setSlots((prev) =>
      prev.map((s) => {
        if (s.kind === "video") return s;
        const clamped = clampSlotImageSize(next, s.aspect_ratio, s.resolution, {
          kind: s.kind,
        });
        return {
          ...s,
          aspect_ratio: clamped.aspect_ratio,
          resolution: clamped.resolution,
        };
      }),
    );
  };

  const setVideoStrategyAndClampSlots = (next: string) => {
    setVideoStrategy(next);
    setSlots((prev) =>
      prev.map((s) => {
        if (s.kind !== "video") return s;
        const clamped = clampSlotImageSize(next, s.aspect_ratio, s.resolution, {
          kind: "video",
        });
        return {
          ...s,
          aspect_ratio: clamped.aspect_ratio,
          resolution: clamped.resolution,
        };
      }),
    );
  };

  const mainSlots = slots.filter((s) => s.kind === "main");
  const detailSlots = slots.filter((s) => s.kind === "detail");
  const videoSlots = slots.filter((s) => s.kind === "video");
  const mainResultMap = new Map(
    Object.entries(mainResultRefs).map(([k, jobId]) => [Number(k), jobId]),
  );
  const detailResultMap = new Map(
    Object.entries(detailResultRefs).map(([k, jobId]) => [Number(k), jobId]),
  );
  const videoResultMap = new Map(
    Object.entries(videoResultRefs).map(([k, jobId]) => [Number(k), jobId]),
  );
  const generatedMainItems: GeneratedMediaItem[] = mainSlots
    .filter((s) => mainResultMap.has(s.list_index))
    .map((s) => {
      const jobId = mainResultMap.get(s.list_index);
      if (!jobId) return null;
      return {
        listIndex: s.list_index,
        displayIndex: s.index,
        jobId,
        imageUrl: `/api/jobs/${jobId}/result/${s.list_index}`,
      };
    })
    .filter(Boolean) as GeneratedMediaItem[];

  const generatedDetailItems: GeneratedMediaItem[] = detailSlots
    .filter((s) => detailResultMap.has(s.list_index))
    .map((s) => {
      const jobId = detailResultMap.get(s.list_index);
      if (!jobId) return null;
      return {
        listIndex: s.list_index,
        displayIndex: s.index,
        jobId,
        imageUrl: `/api/jobs/${jobId}/result/${s.list_index}`,
      };
    })
    .filter(Boolean) as GeneratedMediaItem[];

  const onRefineSlotPrompt = async (listIndex: number) => {
    const slot = slots.find((s) => s.list_index === listIndex);
    if (!slot) return;
    const refineWhites = resolveRefFiles(slot.kind);
    if (!refineWhites.length) {
      appendLog("请至少上传一张参考图，以便结合参考图重构提示词。\n");
      return;
    }
    setBusy(true);
    try {
      const { base, comp } = splitCompetitorSummary(desc);
      const refineStrategy =
        slot.kind === "video" ? videoStrategy : strategy;
      const fd = new FormData();
      fd.append(
        "plan",
        JSON.stringify({
          product_name: name.trim(),
          product_desc: base,
          competitor_summary: comp,
          kind: slot.kind,
          index: slot.index,
          strategy: refineStrategy,
          old_prompt: slot.prompt,
          ref_white_index: slot.ref_white_index ?? 0,
        }),
      );
      refineWhites.forEach((f) => fd.append("whites", f));
      const j = await runJson("/api/plan/single", {
        method: "POST",
        body: fd,
      });
      const prompt = ((j as { prompt: string }).prompt || "").trim();
      if (prompt) {
        updateSlotPrompt(listIndex, prompt);
        appendLog(`槽位 #${listIndex} 提示词重构完成（已结合参考图）。`);
      }
    } catch (e) {
      appendLog(`重构失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const pollJob = async (id: string, kind: "main" | "detail" | "video") => {
    pollAbortRef.current?.abort();
    const controller = new AbortController();
    pollAbortRef.current = controller;
    const sleepWithAbort = (ms: number) =>
      new Promise<void>((resolve, reject) => {
        if (controller.signal.aborted) {
          reject(new DOMException("已取消轮询", "AbortError"));
          return;
        }
        const timer = window.setTimeout(resolve, ms);
        controller.signal.addEventListener(
          "abort",
          () => {
            window.clearTimeout(timer);
            reject(new DOMException("已取消轮询", "AbortError"));
          },
          { once: true },
        );
      });

    try {
      for (let i = 0; i < 7200; i++) {
        const r = await fetch(`/api/jobs/${id}`, {
          headers,
          signal: controller.signal,
        });
        if (!r.ok) throw new Error(await r.text());
        const j = (await r.json()) as {
          status: string;
          progress: number;
          total: number;
          error?: string | null;
          results?: JobResultItem[] | null;
        };
        const next: JobState = {
          jobId: id,
          status: j.status,
          progress: { p: j.progress, t: j.total },
          results: j.results ?? [],
        };
        if (kind === "main") setMainJob(next);
        else if (kind === "detail") setDetailJob(next);
        else setVideoJob(next);
        if (j.status === "completed") return j.results ?? [];
        if (j.status === "cancelled") return j.results ?? [];
        if (j.status === "failed") throw new Error(j.error || "任务失败");
        await sleepWithAbort(kind === "video" ? 5000 : 1500);
      }
      throw new Error("轮询超时");
    } finally {
      if (pollAbortRef.current === controller) {
        pollAbortRef.current = null;
      }
    }
  };

  const onCancelJob = useCallback(
    async (kind: "main" | "detail" | "video") => {
      const targetJobId =
        kind === "main"
          ? mainJob.jobId
          : kind === "detail"
            ? detailJob.jobId
            : videoJob.jobId;
      if (!targetJobId) return;
      try {
        const r = await fetch(`/api/jobs/${targetJobId}/cancel`, {
          method: "POST",
          headers,
        });
        if (!r.ok) throw new Error(await r.text());
        appendLog(`已请求取消任务：${targetJobId}`);
      } catch (e) {
        appendLog(`取消任务失败：${e}`);
      }
    },
    [appendLog, detailJob.jobId, headers, mainJob.jobId, videoJob.jobId],
  );

  const onGenerate = async (
    kind: "main" | "detail" | "video",
    onlyIndices: number[] | null = null,
  ) => {
    const sourceWhiteFiles = resolveRefFiles(kind);
    const targetSlots = slots.filter((s) => s.kind === kind);
    if (!sourceWhiteFiles.length || !targetSlots.length) {
      appendLog(
        kind === "video"
          ? "请先选择详情参考图并生成视频提示词。"
          : "请先上传白底图并生成提示词。",
      );
      return;
    }
    setBusy(true);
    setActivePlanKind(kind);
    const touchedIndices = (
      onlyIndices ?? targetSlots.map((s) => s.list_index)
    ).map((i) => Number(i));
    const resetJob = (prev: JobState): JobState => ({
      ...prev,
      jobId: null,
      status: "",
      progress: { p: 0, t: 0 },
      results: prev.results,
    });
    if (kind === "main") setMainJob(resetJob);
    else if (kind === "detail") setDetailJob(resetJob);
    else setVideoJob(resetJob);

    const genStrategy = kind === "video" ? videoStrategy : strategy;
    const kindLabel =
      kind === "main" ? "主图" : kind === "detail" ? "详情图" : "视频";
    try {
      const jobPayload = {
        slot_jobs: targetSlots.map((s) => {
          const clamped = clampSlotImageSize(
            genStrategy,
            s.aspect_ratio,
            s.resolution,
            { kind: s.kind },
          );
          return {
            list_index: s.list_index,
            kind: s.kind,
            index: s.index,
            prompt: s.prompt,
            export_path: null,
            ref_image_path: null,
            ref_white_index: s.ref_white_index,
            aspect_ratio: clamped.aspect_ratio,
            resolution: clamped.resolution,
            duration: kind === "video" ? s.duration ?? 5 : undefined,
          };
        }),
        fmt: kind === "video" ? "MP4" : "JPG",
        strategy: genStrategy,
        only_indices: onlyIndices,
        skip_done: true,
      };
      const fd = new FormData();
      fd.append("job", JSON.stringify(jobPayload));
      sourceWhiteFiles.forEach((f) => fd.append("whites", f));
      const r = await fetch("/api/jobs", { method: "POST", headers, body: fd });
      if (!r.ok) throw new Error(await r.text());
      const created = (await r.json()) as { id: string };
      if (kind === "main")
        setMainJob((prev) => ({ ...prev, jobId: created.id }));
      else if (kind === "detail")
        setDetailJob((prev) => ({ ...prev, jobId: created.id }));
      else setVideoJob((prev) => ({ ...prev, jobId: created.id }));
      appendLog(`任务已创建：${created.id}`);
      const completedResults = (await pollJob(
        created.id,
        kind,
      )) as JobResultItem[];
      const succeededSet = new Set(
        completedResults
          .filter((r) => r.status !== "failed" && !!r.export_path)
          .map((r) => r.list_index),
      );
      const failedResults = completedResults.filter(
        (r) => r.status === "failed" || !r.export_path,
      );
      const succeededIndices = touchedIndices.filter((idx) =>
        succeededSet.has(idx),
      );
      const mergeRefs = (prev: ResultRefMap) => {
        const next = { ...prev };
        for (const idx of succeededIndices) next[idx] = created.id;
        return next;
      };
      if (kind === "main") setMainResultRefs(mergeRefs);
      else if (kind === "detail") setDetailResultRefs(mergeRefs);
      else setVideoResultRefs(mergeRefs);
      if (failedResults.length > 0) {
        const detail = failedResults
          .map((f) => `#${f.list_index}(${f.error || "未知错误"})`)
          .join("，");
        appendLog(
          `${kindLabel}部分失败：成功 ${succeededIndices.length}，失败 ${failedResults.length}（${detail}）。可对失败槽位单独重生成。\n`,
        );
      } else {
        appendLog(
          `${kindLabel}${onlyIndices?.length ? `（槽位 ${onlyIndices.join(",")}）` : ""}生成完成，可下载 ZIP。\n`,
        );
      }
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") {
        return;
      }
      appendLog(
        `${kindLabel}${onlyIndices?.length ? `（槽位 ${onlyIndices.join(",")}）` : ""}生成失败：${e}`,
      );
      if (kind === "main") setMainJob((prev) => ({ ...prev, status: "error" }));
      else if (kind === "detail")
        setDetailJob((prev) => ({ ...prev, status: "error" }));
      else setVideoJob((prev) => ({ ...prev, status: "error" }));
    } finally {
      setBusy(false);
    }
  };

  const onDownloadZip = (kind: "main" | "detail" | "video") => {
    const targetJobId =
      kind === "main"
        ? mainJob.jobId
        : kind === "detail"
          ? detailJob.jobId
          : videoJob.jobId;
    if (!targetJobId) {
      appendLog("暂无可打包下载的任务。\n");
      toast.warning("暂无批量下载任务");
      return;
    }
    const label =
      kind === "main" ? "主图" : kind === "detail" ? "详情图" : "视频";
    void downloadAuthenticatedFile(
      `/api/jobs/${targetJobId}/bundle`,
      `onemix_${kind}_${targetJobId}.zip`,
      headers,
    )
      .then(() => appendLog(`已开始批量下载 ${label} ZIP。\n`))
      .catch((e) => {
        appendLog(`批量下载失败：${e}`);
        toast.error("批量下载失败");
      });
  };

  const onDownloadAllPackage = useCallback(() => {
    const items: Array<{
      job_id: string;
      list_index: number;
      kind: "main" | "detail" | "video";
      index: number;
    }> = [];
    for (const s of slots) {
      const jobId =
        s.kind === "main"
          ? mainResultRefs[s.list_index]
          : s.kind === "detail"
            ? detailResultRefs[s.list_index]
            : videoResultRefs[s.list_index];
      if (!jobId) continue;
      items.push({
        job_id: jobId,
        list_index: s.list_index,
        kind: s.kind,
        index: s.index,
      });
    }
    if (!items.length) {
      appendLog("暂无生成结果可打包，请先完成主图/详情图/视频生成。\n");
      toast.warning("暂无生成结果可打包");
      return;
    }
    const safeName = (name.trim() || "onemix").replace(/[^\w\u4e00-\u9fff-]+/g, "_");
    const filename = `${safeName}_全部素材.zip`;
    setBusy(true);
    void downloadAuthenticatedPost(
      "/api/jobs/bundle-all",
      filename,
      { items, product_name: name.trim() },
      headers,
    )
      .then(() => {
        const counts = {
          main: items.filter((i) => i.kind === "main").length,
          detail: items.filter((i) => i.kind === "detail").length,
          video: items.filter((i) => i.kind === "video").length,
        };
        appendLog(
          `已打包下载全部素材：主图 ${counts.main}、详情 ${counts.detail}、视频 ${counts.video} → ${filename}\n`,
        );
        toast.success("全部素材已开始下载");
      })
      .catch((e) => {
        appendLog(`一键打包失败：${e}`);
        toast.error("一键打包失败");
      })
      .finally(() => setBusy(false));
  }, [
    appendLog,
    detailResultRefs,
    headers,
    mainResultRefs,
    name,
    slots,
    videoResultRefs,
  ]);

  const onDownloadOneResult = useCallback(
    (kind: "main" | "detail" | "video", item: ResultThumbItem) => {
      const safeLabel = item.label.replace(/\s+/g, "_");
      const ext = kind === "video" ? "mp4" : "jpg";
      const filename = `onemix_${kind}_${safeLabel}.${ext}`;
      void downloadAuthenticatedFile(item.imageUrl, filename, headers)
        .then(() => appendLog(`已下载：${filename}\n`))
        .catch((e) => {
          appendLog(`下载失败：${e}`);
          toast.error("下载失败");
        });
    },
    [appendLog, headers],
  );

  const onSaveAccessToken = async () => {
    const trimmed = accessTokenInput.trim();
    if (!trimmed) {
      appendLog("请先输入服务端访问令牌。\n");
      return;
    }
    setBusy(true);
    try {
      const ok = await loadServerSettings(trimmed);
      if (ok) {
        setAccessToken(trimmed);
        setAccessTokenInput(trimmed);
        appendLog("已保存并验证服务端访问令牌。\n");
        toast.success("访问令牌已保存");
      } else {
        appendLog("访问令牌验证失败，请检查是否与服务端 ONEMIX_ACCESS_TOKEN 一致。\n");
        toast.error("访问令牌无效");
      }
    } finally {
      setBusy(false);
    }
  };

  const onClearAccessToken = async () => {
    setBusy(true);
    try {
      setAccessToken("");
      setAccessTokenInput("");
      await fetch("/api/auth/logout", { method: "POST" });
      appendLog("已清除本地保存的访问令牌。\n");
      await loadServerSettings("");
    } catch (e) {
      appendLog(`清除访问令牌失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onSaveKeyToServer = async () => {
    if (!apiKey.trim()) {
      appendLog("请先输入 API Key。\n");
      return;
    }
    setBusy(true);
    try {
      const r = await fetch("/api/settings/dashscope-key", {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey.trim() }),
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已保存服务端默认 Key。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`保存失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onClearServerKey = async () => {
    setBusy(true);
    try {
      const r = await fetch("/api/settings/dashscope-key", {
        method: "DELETE",
        headers,
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已清除服务端默认 Key。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`清除失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onSaveArkKeyToServer = async () => {
    if (!arkKey.trim()) {
      appendLog("请先输入即梦 ARK Key。\n");
      return;
    }
    setBusy(true);
    try {
      const r = await fetch("/api/settings/ark-key", {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: arkKey.trim() }),
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已保存服务端默认即梦 Key。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`保存即梦 Key 失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onClearArkServerKey = async () => {
    setBusy(true);
    try {
      const r = await fetch("/api/settings/ark-key", {
        method: "DELETE",
        headers,
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已清除服务端默认即梦 Key。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`清除即梦 Key 失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onSaveGptImageKeyToServer = async () => {
    if (!gptImageKey.trim()) {
      appendLog("请先输入 GPT-image-2 / OpenAI Key。\n");
      return;
    }
    setBusy(true);
    try {
      const r = await fetch("/api/settings/gpt-image-key", {
        method: "PUT",
        headers: { ...headers, "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: gptImageKey.trim() }),
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已保存 GPT-image-2 Key（可选增强，不影响正常出图）。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`保存 GPT-image-2 Key 失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onClearGptImageServerKey = async () => {
    setBusy(true);
    try {
      const r = await fetch("/api/settings/gpt-image-key", {
        method: "DELETE",
        headers,
      });
      if (!r.ok) throw new Error(await r.text());
      appendLog("已清除 GPT-image-2 Key。\n");
      await loadServerSettings();
    } catch (e) {
      appendLog(`清除 GPT-image-2 Key 失败：${e}`);
    } finally {
      setBusy(false);
    }
  };

  const onSyncArkSeedreamModels = useCallback(async () => {
    if (!arkKey.trim() && !serverSettings?.has_ark_key) {
      appendLog("请先配置即梦 ARK Key，再同步豆包模型。\n");
      toast.warning("请先配置即梦 ARK Key");
      return;
    }
    setSyncingStrategies(true);
    try {
      const r = await fetch("/api/settings/ark-seedream-models", {
        method: "GET",
        headers,
      });
      if (!r.ok) throw new Error(await r.text());
      const j = (await r.json()) as { models: ArkSeedreamModel[] };
      setArkSyncedModels(j.models || []);
      const models = j.models || [];
      const openN = models.filter((m) => (m.status ?? (m.owned ? "open" : "closed")) === "open").length;
      const closedN = models.filter(
        (m) => (m.status ?? (m.owned ? "open" : "closed")) === "closed",
      ).length;
      appendLog(
        `已探测豆包 Seedream：已开通 ${openN}，未开通 ${closedN}（共 ${models.length}）。\n`,
      );
      toast.success(`豆包：已开通 ${openN} / 未开通 ${closedN}`);
    } catch (e) {
      appendLog(`同步豆包模型失败：${e}`);
      toast.error("同步豆包模型失败");
    } finally {
      setSyncingStrategies(false);
    }
  }, [appendLog, arkKey, headers, serverSettings?.has_ark_key]);

  const onSyncQwenImageModels = useCallback(async () => {
    if (!apiKey.trim() && !serverSettings?.has_dashscope_key) {
      appendLog("请先配置阿里百炼 Key，再同步千问模型。\n");
      toast.warning("请先配置阿里百炼 Key");
      return;
    }
    setSyncingStrategies(true);
    try {
      const r = await fetch("/api/settings/dashscope-qwen-image-models", {
        method: "GET",
        headers,
      });
      if (!r.ok) throw new Error(await r.text());
      const j = (await r.json()) as { models: DashScopeQwenImageModel[] };
      setQwenSyncedModels(j.models || []);
      const n = (j.models || []).length;
      appendLog(`已同步千问 Qwen-Image 模型 ${n} 个。\n`);
      toast.success(`已同步 ${n} 个千问图像模型`);
    } catch (e) {
      appendLog(`同步千问模型失败：${e}`);
      toast.error("同步千问模型失败");
    } finally {
      setSyncingStrategies(false);
    }
  }, [appendLog, apiKey, headers, serverSettings?.has_dashscope_key]);

  const onSyncGenerationModels = useCallback(async () => {
    const canArk = !!arkKey.trim() || !!serverSettings?.has_ark_key;
    const canDs = !!apiKey.trim() || !!serverSettings?.has_dashscope_key;
    if (!canArk && !canDs) {
      appendLog("请先配置豆包 ARK 或阿里百炼 Key，再同步模型开通状态。\n");
      toast.warning("请先配置 API Key");
      return;
    }
    setSyncingStrategies(true);
    const notes: string[] = [];
    try {
      if (canArk) {
        try {
          const r = await fetch("/api/settings/ark-seedream-models", {
            method: "GET",
            headers,
          });
          if (!r.ok) throw new Error(await r.text());
          const j = (await r.json()) as { models: ArkSeedreamModel[] };
          setArkSyncedModels(j.models || []);
          const openN = (j.models || []).filter(
            (m) => (m.status ?? (m.owned ? "open" : "closed")) === "open",
          ).length;
          const closedN = (j.models || []).filter(
            (m) => (m.status ?? (m.owned ? "open" : "closed")) === "closed",
          ).length;
          notes.push(`豆包 ${openN}开/${closedN}未开`);
        } catch (e) {
          appendLog(`同步豆包模型失败：${e}`);
          notes.push("豆包失败");
        }
      }
      if (canDs) {
        try {
          const r = await fetch("/api/settings/dashscope-qwen-image-models", {
            method: "GET",
            headers,
          });
          if (!r.ok) throw new Error(await r.text());
          const j = (await r.json()) as { models: DashScopeQwenImageModel[] };
          setQwenSyncedModels(j.models || []);
          notes.push(`千问 ${j.models?.length ?? 0}`);
        } catch (e) {
          appendLog(`同步千问模型失败：${e}`);
          notes.push("千问失败");
        }
      }
      appendLog(`模型开通状态已同步（${notes.join("，")}）。\n`);
      toast.success(`同步完成：${notes.join("，")}`);
    } finally {
      setSyncingStrategies(false);
    }
  }, [
    apiKey,
    appendLog,
    arkKey,
    headers,
    serverSettings?.has_ark_key,
    serverSettings?.has_dashscope_key,
  ]);

  const appendMergedText = useCallback((next: string) => {
    setMergedText((prev) => {
      const base = prev.trimEnd();
      return base ? `${base}\n\n${next}` : next;
    });
  }, []);

  const ocrModal = useOcrModal({
    headers,
    setBusy,
    onAppendText: appendMergedText,
  });

  const onOpenPreview = useCallback((url: string, name: string) => {
    setPreviewImageUrl(url);
    setPreviewImageName(name);
  }, []);

  const onClosePreview = useCallback(() => {
    setPreviewImageUrl(null);
  }, []);

  const onStep3Drop = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      step3Drag.setIsDragOver(false);
      void onDropToWhites(e, "detail");
    },
    [onDropToWhites, step3Drag],
  );

  const onStep4Drop = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      step4Drag.setIsDragOver(false);
      void onDropToWhites(e, "video");
    },
    [onDropToWhites, step4Drag],
  );

  const onNMainInputChange = useCallback((value: string) => {
    const trimmed = value.trim();
    if (trimmed === "") {
      setNMainInput("");
      return;
    }
    if (isDigitsOnly(trimmed)) {
      setNMainInput(trimmed);
      setNMain(Number(trimmed));
    }
  }, []);

  const onNDetailInputChange = useCallback((value: string) => {
    const trimmed = value.trim();
    if (trimmed === "") {
      setNDetailInput("");
      return;
    }
    if (isDigitsOnly(trimmed)) {
      setNDetailInput(trimmed);
      setNDetail(Number(trimmed));
    }
  }, []);

  const onNVideoInputChange = useCallback((value: string) => {
    const trimmed = value.trim();
    if (trimmed === "") {
      setNVideoInput("");
      return;
    }
    if (isDigitsOnly(trimmed)) {
      setNVideoInput(trimmed);
      setNVideo(Number(trimmed));
    }
  }, []);

  const imageLibraries = useImageLibraries({
    headers,
    whiteImageItems,
    detailWhiteImageItems,
    generatedMainItems,
    generatedDetailItems,
    onAppendDetailFiles: detailCol.appendFiles,
    onAppendVideoRefFiles: videoCol.appendFiles,
    appendLog,
  });

  const onMainResultDragStart = useMemo(() => createResultDragStart("主图", "jpg"), []);
  const onDetailResultDragStart = useMemo(() => createResultDragStart("详情图", "jpg"), []);
  const onVideoResultDragStart = useMemo(() => createResultDragStart("视频", "mp4"), []);

  const getRefWhiteItems = useCallback(
    (slot: SlotRow) => {
      if (slot.kind === "video" && videoRefImageItems.length > 0) {
        return videoRefImageItems;
      }
      if (slot.kind === "detail" && detailWhiteImageItems.length > 0) {
        return detailWhiteImageItems;
      }
      return whiteImageItems;
    },
    [detailWhiteImageItems, videoRefImageItems, whiteImageItems],
  );

  const getRefWhiteIndex = useCallback(
    (slot: SlotRow) => {
      const refItems = getRefWhiteItems(slot);
      return normalizedRefWhiteIndex(slot.ref_white_index, refItems.length);
    },
    [getRefWhiteItems],
  );

  return {
    accessToken,
    accessTokenInput,
    setAccessTokenInput,
    authRequired,
    authenticated,
    apiKey,
    setApiKey,
    arkKey,
    setArkKey,
    gptImageKey,
    setGptImageKey,
    headers,
    name,
    setName,
    desc,
    nMain,
    setNMain,
    nDetail,
    setNDetail,
    nVideo,
    setNVideo,
    nMainInput,
    setNMainInput,
    nDetailInput,
    setNDetailInput,
    nVideoInput,
    setNVideoInput,
    strategy,
    setStrategy: setStrategyAndClampSlots,
    videoStrategy,
    setVideoStrategy: setVideoStrategyAndClampSlots,
    strategyGroups,
    videoStrategyGroups: VIDEO_STRATEGY_GROUPS,
    syncingStrategies,
    onSyncArkSeedreamModels,
    onSyncQwenImageModels,
    onSyncGenerationModels,
    mergedText,
    setMergedText,
    keyJson,
    setKeyJson,
    whiteFiles,
    whiteImageItems,
    whiteViewDescs,
    setWhiteViewDescs,
    detailWhiteFiles,
    detailWhiteImageItems,
    videoRefFiles,
    videoRefImageItems,
    previewImageUrl,
    previewImageName,
    slots,
    log,
    busy,
    mainJob,
    detailJob,
    videoJob,
    mainResultRefs,
    detailResultRefs,
    videoResultRefs,
    activePlanKind,
    collapseMainPanel,
    setCollapseMainPanel,
    collapseDetailPanel,
    setCollapseDetailPanel,
    collapseVideoPanel,
    setCollapseVideoPanel,
    serverSettings,
    isStep2DragOver: step2Drag.isDragOver,
    isStep3DragOver: step3Drag.isDragOver,
    isStep4DragOver: step4Drag.isDragOver,
    showSettings,
    setShowSettings,
    showLog,
    setShowLog,
    resultViewMode,
    setResultViewMode,
    currentStep,
    setCurrentStep,
    editingKey,
    setEditingKey,
    ...ocrModal,
    ...imageLibraries,
    mainSlots,
    detailSlots,
    videoSlots,
    mainResultMap,
    detailResultMap,
    videoResultMap,
    generatedMainItems,
    generatedDetailItems,
    appendLog,
    notify,
    loadServerSettings,
    onAddTextFiles,
    onUploadTextFilesClick,
    onSelectWhiteFiles,
    onSelectDetailWhiteFiles,
    onSelectVideoRefFiles,
    onRemoveWhiteFileAt,
    onReplaceWhiteFileAt,
    onRemoveDetailWhiteAt,
    onReplaceDetailWhiteAt,
    onRemoveVideoRefAt,
    onReplaceVideoRefAt,
    refreshWhitePreviewUrl,
    refreshDetailPreviewUrl,
    refreshVideoRefPreviewUrl,
    addGeneratedImageToWhites,
    onDropToWhites,
    onExtractKeyInfo,
    onPlanByKind,
    updateSlotPrompt,
    updateSlotRef,
    updateSlotAspect,
    updateSlotResolution,
    batchUpdateSlotImageSize,
    onRefineSlotPrompt,
    onGenerate,
    onCancelJob,
    onDownloadZip,
    onDownloadAllPackage,
    onDownloadOneResult,
    onSaveAccessToken,
    onClearAccessToken,
    onSaveKeyToServer,
    onClearServerKey,
    onSaveArkKeyToServer,
    onClearArkServerKey,
    onSaveGptImageKeyToServer,
    onClearGptImageServerKey,
    onOpenPreview,
    onClosePreview,
    onStep2DragEnter: step2Drag.onDragEnter,
    onStep2DragOver: step2Drag.onDragOver,
    onStep2DragLeave: step2Drag.onDragLeave,
    onStep3DragEnter: step3Drag.onDragEnter,
    onStep3DragOver: step3Drag.onDragOver,
    onStep3DragLeave: step3Drag.onDragLeave,
    onStep3Drop,
    onStep4DragEnter: step4Drag.onDragEnter,
    onStep4DragOver: step4Drag.onDragOver,
    onStep4DragLeave: step4Drag.onDragLeave,
    onStep4Drop,
    onNMainInputChange,
    onNDetailInputChange,
    onNVideoInputChange,
    onMainResultDragStart,
    onDetailResultDragStart,
    onVideoResultDragStart,
    getRefWhiteItems,
    getRefWhiteIndex,
    normalizedRefWhiteIndex,
  };
}
