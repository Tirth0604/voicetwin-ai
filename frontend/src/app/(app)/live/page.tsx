import { PageHeader } from "@/components/common"
import { LiveAgent } from "@/components/live-agent"

export default function Page() {
  return (
    <>
      <PageHeader title="Live agent">
        Listens, detects questions, answers from your knowledge base, and optionally speaks in your enrolled voice.
        Use only where everyone present knows an AI is assisting.
      </PageHeader>
      <LiveAgent modes={["representative", "meeting", "practice"]} />
    </>
  )
}
