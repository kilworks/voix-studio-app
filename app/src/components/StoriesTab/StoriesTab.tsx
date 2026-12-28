import { FloatingGenerateBox } from '@/components/Generation/FloatingGenerateBox';
import { StoryContent } from './StoryContent';
import { StoryList } from './StoryList';

export function StoriesTab() {
  return (
    <div className="flex flex-col h-full min-h-0 overflow-hidden -mx-3 min-[1000px]:-mx-5">
      {/* Main content area */}
      <div className="flex-1 min-h-0 flex gap-3 min-[1000px]:gap-5 overflow-hidden">
        {/* Left Column - Story List */}
        <div className="flex flex-col min-h-0 overflow-hidden w-[36%] min-w-[250px] max-w-[360px] shrink-0">
          <StoryList />
        </div>

        {/* Right Column - Story Content */}
        <div className="flex flex-col min-h-0 overflow-hidden flex-1 min-w-0 pr-3 min-[1000px]:pr-5">
          <div className="flex-1 min-h-0">
            <StoryContent />
          </div>
          <FloatingGenerateBox showVoiceSelector />
        </div>
      </div>
    </div>
  );
}
