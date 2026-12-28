import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { LinesModel, PickedModel } from '@/lib/voiceModel';

// Draft state for the create voice profile form
export interface ProfileFormDraft {
  name: string;
  description: string;
  language: string;
  personality: string;
  referenceText: string;
  sampleMode: 'upload' | 'record' | 'system';
  /** Which creation mode was open, so a restored draft reopens as itself. */
  voiceSource?: 'clone' | 'builtin' | 'design';
  /** Voice description for a designed profile. */
  designPrompt?: string;
  // Note: File objects can't be persisted, so we store metadata
  sampleFileName?: string;
  sampleFileType?: string;
  sampleFileData?: string; // Base64 encoded
}

interface UIStore {
  // Sidebar
  sidebarOpen: boolean;
  setSidebarOpen: (open: boolean) => void;

  // Modals
  profileDialogOpen: boolean;
  setProfileDialogOpen: (open: boolean) => void;
  editingProfileId: string | null;
  setEditingProfileId: (id: string | null) => void;

  generationDialogOpen: boolean;
  setGenerationDialogOpen: (open: boolean) => void;

  // Selected profile for generation
  selectedProfileId: string | null;
  setSelectedProfileId: (id: string | null) => void;

  // The model picked by hand. Which one speaks is decided in lib/voiceModel.ts, never kept here
  pickedModel: PickedModel | null;
  pickModel: (model: PickedModel) => void;
  // The same on the game lines screen, for all its lines
  linesModel: LinesModel | null;
  pickLinesModel: (model: LinesModel | null) => void;

  // Selected voice in Voices tab inspector
  selectedVoiceId: string | null;
  setSelectedVoiceId: (id: string | null) => void;

  // Profile form draft (for persisting create voice modal state)
  profileFormDraft: ProfileFormDraft | null;
  setProfileFormDraft: (draft: ProfileFormDraft | null) => void;

}

export const useUIStore = create<UIStore>()(
  persist(
    (set) => ({
      sidebarOpen: true,
      setSidebarOpen: (open) => set({ sidebarOpen: open }),

      profileDialogOpen: false,
      setProfileDialogOpen: (open) => set({ profileDialogOpen: open }),
      editingProfileId: null,
      setEditingProfileId: (id) => set({ editingProfileId: id }),

      generationDialogOpen: false,
      setGenerationDialogOpen: (open) => set({ generationDialogOpen: open }),

      selectedProfileId: null,
      setSelectedProfileId: (id) => set({ selectedProfileId: id }),

      pickedModel: null,
      pickModel: (model) => set({ pickedModel: model }),
      linesModel: null,
      pickLinesModel: (model) => set({ linesModel: model }),

      selectedVoiceId: null,
      setSelectedVoiceId: (id) => set({ selectedVoiceId: id }),

      profileFormDraft: null,
      setProfileFormDraft: (draft) => set({ profileFormDraft: draft }),

    }),
    {
      name: 'voicebox-ui',
      partialize: (state) => ({
        selectedProfileId: state.selectedProfileId,
      }),
    },
  ),
);
