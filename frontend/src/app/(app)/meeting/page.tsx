import { PageHeader } from "@/components/common"
import { LiveAgent } from "@/components/live-agent"

export default function Page() {
  return (
    <>
      <PageHeader title="Meeting copilot">
        Hears questions in your meeting (microphone or the meeting tab) and answers in your voice. Before it says
        anything, it always tells the meeting it is your AI assistant. That disclosure can&apos;t be turned off.
      </PageHeader>
      <LiveAgent modes={["meeting", "representative"]} defaultAnswerMode="meeting" />
    </>
  )
}
