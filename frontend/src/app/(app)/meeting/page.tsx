import { PageHeader } from "@/components/common"
import { LiveAgent } from "@/components/live-agent"

export default function Page() {
  return (
    <>
      <PageHeader title="Meeting copilot">
        Drafts answers to questions asked in your meeting. Nothing is spoken until you approve a draft.
      </PageHeader>
      <LiveAgent fixedMode="meeting" defaultAnswerMode="meeting" />
    </>
  )
}
