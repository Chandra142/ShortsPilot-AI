import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Calendar, Check, ChevronDown, Download, ExternalLink, Eye, Trash2, Upload } from "lucide-react";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";
import { apiFetch } from "@/lib/api";
import { formatDuration, formatStatusLabel } from "@/lib/utils";

export function LibraryPage() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [previewVideo, setPreviewVideo] = useState<any | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [notice, setNotice] = useState("");

  const { data, isLoading } = useQuery({
    queryKey: ["videos", filter],
    queryFn: () => apiFetch<{ videos: any[] }>(`/api/videos?status=${filter}`),
  });

  async function act(path: string, method = "POST", body?: any) {
    setNotice("");
    try {
      await apiFetch(path, { method, body: body ? JSON.stringify(body) : undefined });
      setNotice("Updated successfully.");
      qc.invalidateQueries({ queryKey: ["videos"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    } catch (err: any) {
      setNotice(err.message || "Action failed.");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Library</h1>
        <div className="flex flex-wrap gap-1.5">
          {[
            ["all", "All"],
            ["READY_FOR_REVIEW", "Ready"],
            ["APPROVED", "Approved"],
            ["SCHEDULED", "Scheduled"],
            ["PUBLISHED", "Published"],
          ].map(([k, lbl]) => (
            <Button key={k} size="sm" variant={filter === k ? "default" : "outline"} onClick={() => setFilter(k)}>
              {lbl}
            </Button>
          ))}
        </div>
      </div>

      {notice && <Card className="px-4 py-2.5 text-sm">{notice}</Card>}
      {isLoading && <p className="text-sm text-muted-foreground">Loading videos...</p>}

      {previewVideo && (
        <Card className="space-y-3 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">{previewVideo.title}</h2>
            <Button size="sm" variant="ghost" onClick={() => setPreviewVideo(null)}>Close</Button>
          </div>
          <video
            src={`/api/videos/${previewVideo.id}/media/video`}
            controls
            className="mx-auto max-h-[460px] rounded-md border border-border"
          />
        </Card>
      )}

      <div className="space-y-3">
        {(data?.videos || []).map((v) => {
          const isOpen = expandedId === v.id;
          return (
            <Card key={v.id} className="p-4 sm:p-5">
              <div className="flex flex-col gap-4 sm:flex-row">
                {v.has_cover_file ? (
                  <img
                    src={`/api/videos/${v.id}/media/cover`}
                    alt={`Cover for ${v.title}`}
                    className="h-32 w-20 shrink-0 rounded-md border border-border object-cover"
                  />
                ) : (
                  <div className="flex h-32 w-20 shrink-0 items-center justify-center rounded-md border border-border bg-muted text-xs text-muted-foreground">
                    No cover
                  </div>
                )}

                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <h2 className="text-sm font-semibold sm:text-base">{v.title}</h2>
                    <Badge variant={v.status === "PUBLISHED" ? "green" : v.status === "APPROVED" ? "violet" : "neutral"}>
                      {formatStatusLabel(v.status)}
                    </Badge>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {v.category_label} • {formatDuration(v.duration_seconds)} • {v.views !== null && v.views !== undefined ? `${v.views.toLocaleString()} views` : v.privacy_status === "private" ? "Private" : "—"} • {String(v.created_at).slice(0, 10)}
                    {v.part_number ? ` • Part ${v.part_number}/${v.total_parts}` : ""}
                    {v.youtube_url && !v.has_video_file ? " • YouTube link only" : ""}
                  </p>
                  <div className="flex flex-wrap gap-2 pt-1">
                    {v.youtube_url && (
                      <a href={v.youtube_url} target="_blank" rel="noreferrer">
                        <Button size="sm" variant={v.has_video_file ? "outline" : "default"}>
                          <ExternalLink className="h-3.5 w-3.5" /> Watch on YouTube
                        </Button>
                      </a>
                    )}
                    {v.has_video_file && (
                      <Button size="sm" variant="outline" onClick={() => setPreviewVideo(v)}>
                        <Eye className="h-3.5 w-3.5" /> Preview
                      </Button>
                    )}
                    {v.has_video_file && (
                      <a href={`/api/videos/${v.id}/media/video`} download>
                        <Button size="sm" variant="outline"><Download className="h-3.5 w-3.5" /> Download</Button>
                      </a>
                    )}
                    {v.status === "READY_FOR_REVIEW" && v.quality_status !== "FAIL" && (
                      <Button size="sm" onClick={() => act(`/api/videos/${v.id}/approve`)}>
                        <Check className="h-3.5 w-3.5" /> Approve
                      </Button>
                    )}
                    {v.status === "APPROVED" && !v.is_offline_demo && (
                      <>
                        <Button size="sm" variant="outline" onClick={() => act(`/api/videos/${v.id}/schedule`, "POST", { visibility: "private", confirm_approval: true })}>
                          <Upload className="h-3.5 w-3.5" /> Upload private
                        </Button>
                        <Button size="sm" onClick={() => act(`/api/videos/${v.id}/schedule`, "POST", { visibility: "scheduled", confirm_approval: true })}>
                          <Calendar className="h-3.5 w-3.5" /> Schedule
                        </Button>
                      </>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        if (isOpen) {
                          setExpandedId(null);
                        } else {
                          setExpandedId(v.id);
                          setEditTitle(v.title);
                          setEditDesc(v.description || "");
                        }
                      }}
                    >
                      <ChevronDown className="h-3.5 w-3.5" /> Details
                    </Button>
                  </div>

                  {isOpen && (
                    <div className="mt-4 space-y-3 border-t border-border pt-4 text-xs">
                      {v.has_narration_file && (
                        <div>
                          <div className="mb-1 font-medium">Narration preview</div>
                          <audio src={`/api/videos/${v.id}/media/audio`} controls className="w-full" />
                        </div>
                      )}
                      <div className="space-y-2">
                        <div className="font-medium">Edit metadata</div>
                        <Input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} />
                        <Textarea value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
                        <Button size="sm" variant="outline" onClick={() => act(`/api/videos/${v.id}`, "PATCH", { title: editTitle, description: editDesc, hashtags: v.hashtags })}>
                          Save metadata
                        </Button>
                      </div>
                      <div className="text-muted-foreground">
                        Quality status: <strong>{v.quality_status}</strong> • Attribution sources: {(v.sources || []).length}
                      </div>
                      <Button
                        size="sm"
                        variant="destructive"
                        onClick={() => {
                          if (window.confirm("Delete this video permanently?")) {
                            act(`/api/videos/${v.id}?confirm=true`, "DELETE");
                          }
                        }}
                      >
                        <Trash2 className="h-3.5 w-3.5" /> Delete video
                      </Button>
                    </div>
                  )}
                </div>
              </div>
            </Card>
          );
        })}
        {!isLoading && (data?.videos || []).length === 0 && (
          <Card className="p-8 text-center text-sm text-muted-foreground">
            No videos found for this filter.
          </Card>
        )}
      </div>
    </div>
  );
}
