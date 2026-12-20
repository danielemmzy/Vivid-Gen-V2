import { Suspense } from "react";
import Link from "next/link";
import { FileVideo2 } from "lucide-react";
import { TextToVideoForm } from "~/components/create/text-to-video-form";

export default function TextToVideoPage() {
  return (
    <div className="studio-studio-page">
      <div className="studio-workbench-head">
        <div className="studio-workbench-crumbs">
          <Link href="/dashboard">Studio</Link>
          <span>/</span>
          <Link href="/create">Create</Link>
          <span>/</span>
          <span className="is-current">Text to Video</span>
        </div>
        <div className="studio-workbench-stats">
          <span className="studio-stat-pill">
            <FileVideo2 aria-hidden="true" className="size-3.5" />
            <strong>Plan first</strong> render after approval
          </span>
        </div>
      </div>
      <Suspense
        fallback={
          <p className="text-muted-foreground text-[13px] leading-5">Loading studio…</p>
        }
      >
        <TextToVideoForm />
      </Suspense>
    </div>
  );
}
