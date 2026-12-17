import { RefreshCw } from "lucide-react";
import type { ServerSettings } from "@/types";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { KeyCard } from "./KeyCard";
import { KeyEditForm } from "./KeyEditForm";

type SettingsDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  serverSettings: ServerSettings | null;
  authRequired?: boolean;
  authenticated?: boolean;
  accessToken?: string;
  accessTokenInput?: string;
  setAccessTokenInput?: (v: string) => void;
  onSaveAccessToken?: () => void | Promise<void>;
  onClearAccessToken?: () => void | Promise<void>;
  apiKey: string;
  setApiKey: (v: string) => void;
  arkKey: string;
  setArkKey: (v: string) => void;
  gptImageKey: string;
  setGptImageKey: (v: string) => void;
  editingKey: "access_token" | "dashscope" | "ark" | "gpt_image" | null;
  setEditingKey: (v: "access_token" | "dashscope" | "ark" | "gpt_image" | null) => void;
  onSaveDashScope: () => void | Promise<void>;
  onClearDashScope: () => void | Promise<void>;
  onSaveArk: () => void | Promise<void>;
  onClearArk: () => void | Promise<void>;
  onSaveGptImage: () => void | Promise<void>;
  onClearGptImage: () => void | Promise<void>;
  onSyncArkModels?: () => void | Promise<void>;
  onSyncQwenModels?: () => void | Promise<void>;
  syncingArkModels?: boolean;
  syncingQwenModels?: boolean;
  busy: boolean;
};

export function SettingsDialog({
  open,
  onOpenChange,
  serverSettings,
  authRequired = false,
  authenticated = true,
  accessToken = "",
  accessTokenInput = "",
  setAccessTokenInput,
  onSaveAccessToken,
  onClearAccessToken,
  apiKey,
  setApiKey,
  arkKey,
  setArkKey,
  gptImageKey,
  setGptImageKey,
  editingKey,
  setEditingKey,
  onSaveDashScope,
  onClearDashScope,
  onSaveArk,
  onClearArk,
  onSaveGptImage,
  onClearGptImage,
  onSyncArkModels,
  onSyncQwenModels,
  syncingArkModels = false,
  syncingQwenModels = false,
  busy,
}: SettingsDialogProps) {
  const handleSaveDashScope = async () => {
    await onSaveDashScope();
    setEditingKey(null);
  };

  const handleSaveArk = async () => {
    await onSaveArk();
    setEditingKey(null);
  };

  const handleSaveGptImage = async () => {
    await onSaveGptImage();
    setEditingKey(null);
  };

  const canSyncArk = !!arkKey.trim() || !!serverSettings?.has_ark_key;
  const canSyncQwen = !!apiKey.trim() || !!serverSettings?.has_dashscope_key;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-lg overflow-y-auto">
        <DialogHeader>
          <DialogTitle>API Key 设置</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          {onSaveAccessToken && onClearAccessToken && setAccessTokenInput ? (
            <KeyCard
              title="服务端访问令牌 (X-OneMix-Token)"
              configured={authRequired ? authenticated && !!accessToken : !!accessToken}
              preview={
                accessToken
                  ? accessToken.length >= 4
                    ? `****${accessToken.slice(-4)}`
                    : "****"
                  : null
              }
              editing={editingKey === "access_token"}
              onToggleEdit={() =>
                setEditingKey(editingKey === "access_token" ? null : "access_token")
              }
              description={
                authRequired
                  ? authenticated
                    ? "服务端已启用访问鉴权，当前令牌有效（保存在当前浏览器本地）。"
                    : "服务端已启用访问鉴权，请先填写有效的访问令牌（对应环境变量 ONEMIX_ACCESS_TOKEN）。"
                  : "服务端未启用访问鉴权；仅在部署端设置了 ONEMIX_ACCESS_TOKEN 时需要填写。"
              }
            >
              <KeyEditForm
                label="访问令牌"
                defaultValue={accessTokenInput}
                onValueChange={setAccessTokenInput}
                onSave={async () => {
                  await onSaveAccessToken();
                  setEditingKey(null);
                }}
                onClear={onClearAccessToken}
                busy={busy}
                placeholder="输入服务端访问令牌"
              />
            </KeyCard>
          ) : null}
          <KeyCard
            title="阿里百炼 (DashScope)"
            configured={!!serverSettings?.has_dashscope_key}
            preview={serverSettings?.dashscope_key_preview}
            editing={editingKey === "dashscope"}
            onToggleEdit={() =>
              setEditingKey(editingKey === "dashscope" ? null : "dashscope")
            }
            consoleHref="https://bailian.console.aliyun.com/cn-beijing?tab=model#/api-key"
            consoleLabel="打开阿里百炼控制台"
          >
            <KeyEditForm
              defaultValue={apiKey}
              onValueChange={setApiKey}
              onSave={handleSaveDashScope}
              onClear={onClearDashScope}
              busy={busy}
              placeholder="输入 DashScope Key"
            />
            {onSyncQwenModels ? (
              <div className="mt-3 space-y-1.5 border-t border-border pt-3">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="w-full"
                  disabled={busy || syncingQwenModels || !canSyncQwen}
                  onClick={() => void onSyncQwenModels()}
                >
                  <RefreshCw
                    className={`h-4 w-4 ${syncingQwenModels ? "animate-spin" : ""}`}
                  />
                  同步 Qwen-Image 开通状态
                </Button>
                <p className="text-xs text-muted-foreground">
                  调用百炼 Models.list / Models.get，过滤 qwen-image；未在账号可见则不会标「已开通」。
                </p>
              </div>
            ) : null}
          </KeyCard>
          <KeyCard
            title="火山方舟"
            configured={!!serverSettings?.has_ark_key}
            preview={serverSettings?.ark_key_preview}
            editing={editingKey === "ark"}
            onToggleEdit={() => setEditingKey(editingKey === "ark" ? null : "ark")}
            description="服务端默认 Key，用于 LLM、图像与视频生成"
            consoleHref="https://console.volcengine.com/ark/region:cn-beijing/openManagement"
            consoleLabel="打开火山方舟控制台"
          >
            <KeyEditForm
              defaultValue={arkKey}
              onValueChange={setArkKey}
              onSave={handleSaveArk}
              onClear={onClearArk}
              busy={busy}
              placeholder="输入火山方舟 API Key"
            />
            {onSyncArkModels ? (
              <div className="mt-3 space-y-1.5 border-t border-border pt-3">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="w-full"
                  disabled={busy || syncingArkModels || !canSyncArk}
                  onClick={() => void onSyncArkModels()}
                >
                  <RefreshCw
                    className={`h-4 w-4 ${syncingArkModels ? "animate-spin" : ""}`}
                  />
                  同步 Seedream 模型列表
                </Button>
                <p className="text-xs text-muted-foreground">
                  调用方舟模型列表，并对 Seedream 做免出图开通探测（未开通会标「未开通」）。
                </p>
              </div>
            ) : null}
          </KeyCard>
          <KeyCard
            title="GPT-image-2（可选）"
            configured={!!serverSettings?.has_gpt_image_key}
            preview={serverSettings?.gpt_image_key_preview}
            editing={editingKey === "gpt_image"}
            onToggleEdit={() =>
              setEditingKey(editingKey === "gpt_image" ? null : "gpt_image")
            }
            description="可选增强项：不配置不影响主图 / 详情图 / 视频的正常生成；配置后可额外启用 GPT-image-2，属于锦上添花。"
            consoleHref="https://platform.openai.com/api-keys"
            consoleLabel="打开 OpenAI 控制台"
          >
            <KeyEditForm
              defaultValue={gptImageKey}
              onValueChange={setGptImageKey}
              onSave={handleSaveGptImage}
              onClear={onClearGptImage}
              busy={busy}
              placeholder="输入 OpenAI API Key（GPT-image-2）"
            />
          </KeyCard>
        </div>
      </DialogContent>
    </Dialog>
  );
}
