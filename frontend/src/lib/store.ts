import { create } from "zustand"
import { persist } from "zustand/middleware"

type Auth = {
  access: string | null
  refresh: string | null
  email: string | null
  set: (t: { access: string; refresh: string; email?: string | null }) => void
  clear: () => void
}

export const useAuth = create<Auth>()(
  persist(
    (set) => ({
      access: null,
      refresh: null,
      email: null,
      set: ({ access, refresh, email }) =>
        set((s) => ({ access, refresh, email: email ?? s.email })),
      clear: () => set({ access: null, refresh: null, email: null }),
    }),
    { name: "vt-auth" },
  ),
)
