import { EffectsDetail } from './EffectsDetail';
import { EffectsList } from './EffectsList';

export function EffectsTab() {
  return (
    <div className="flex flex-col h-full min-h-0 overflow-hidden -mx-3 min-[1000px]:-mx-5">
      <div className="flex-1 min-h-0 flex gap-3 min-[1000px]:gap-5 overflow-hidden">
        {/* Left - Presets list */}
        <div className="w-[36%] min-w-[250px] max-w-[360px] shrink-0 flex flex-col min-h-0">
          <EffectsList />
        </div>

        {/* Right - Detail / editor */}
        <div className="flex-1 min-w-0 min-h-0 flex flex-col pr-3 min-[1000px]:pr-5">
          <EffectsDetail />
        </div>
      </div>
    </div>
  );
}
