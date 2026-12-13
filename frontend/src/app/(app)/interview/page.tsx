import { PageHeader } from "@/components/common"
import { LiveAgent } from "@/components/live-agent"

export default function Page() {
  return (
    <>
      <PageHeader title="Practice">
        The agent plays an interviewer or a meeting colleague and asks you questions out loud. Answer in your own words,
        then hear a model answer in your cloned voice and style, with feedback. Only you hear it.
      </PageHeader>
      <LiveAgent fixedMode="practice" defaultAnswerMode="behavioral" />
    </>
  )
}
