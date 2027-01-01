import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds || 0));
  return `${s}s`;
}

export function formatStatusLabel(status: string): string {
  const map: Record<string, string> = {
    READY_FOR_REVIEW: "Ready",
    APPROVED: "Approved",
    UPLOADED_PRIVATE: "Uploaded",
    SCHEDULED: "Scheduled",
    PUBLISHED: "Published",
    PAUSED_WAITING_QUOTA: "Paused",
    PAUSED_WAITING_API: "Paused",
    PAUSED_RESOURCES: "Paused",
    FAILED: "Failed",
    REJECTED: "Draft",
    CANCELLED: "Cancelled",
  };
  return map[status] || status.replace(/_/g, " ");
}
