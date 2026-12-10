import { PageHeader } from "@/components/common"
import { LiveAgent } from "@/components/live-agent"

export default function Page() {
  return (
    <>
      <PageHeader title="Mock interview">
        Practice: ask yourself interview questions out loud or type them, and hear how your twin would answer from
        your resume and projects. For practice only, not for live interviews.
      </PageHeader>
      <LiveAgent fixedMode="interview" defaultAnswerMode="behavioral" />
    </>
  )
}
