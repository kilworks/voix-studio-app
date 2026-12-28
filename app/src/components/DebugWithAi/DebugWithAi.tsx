import { useQuery } from '@tanstack/react-query';
import { Bot, Copy, ExternalLink, Loader2, Save, Wrench } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { getReport, useDebugStore, withStory } from '@/lib/debugWithAi';
import { usePlatform } from '@/platform/PlatformContext';

const SITES = [
  { name: 'Claude', address: 'https://claude.ai/new' },
  { name: 'ChatGPT', address: 'https://chatgpt.com/' },
];

/** Next to every error, and in the settings. */
export function DebugButton({ error, className }: { error?: string; className?: string }) {
  const { t } = useTranslation();
  const show = useDebugStore((state) => state.show);
  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className={className}
      onClick={() => show(error)}
    >
      <Bot />
      {t('debug.button')}
    </Button>
  );
}

/** The panel, once for the whole app: it also works before the server starts. */
export function DebugDialog() {
  const { open, close } = useDebugStore();
  return (
    <Dialog open={open} onOpenChange={(next) => !next && close()}>
      {open && <Panel />}
    </Dialog>
  );
}

function Panel() {
  const { t } = useTranslation();
  const { lifecycle, filesystem } = usePlatform();
  const error = useDebugStore((state) => state.error);
  const [story, setStory] = useState('');
  const [said, setSaid] = useState('');
  const [failed, setFailed] = useState('');
  const [asking, setAsking] = useState(false);
  const [working, setWorking] = useState(false);
  const [claudeCode, setClaudeCode] = useState(false);
  const report = useQuery({
    queryKey: ['problem-report'],
    queryFn: () => getReport(lifecycle, error),
    gcTime: 0,
    retry: false,
    networkMode: 'always',
    refetchOnWindowFocus: false,
  });
  const text = report.data ? withStory(report.data, story) : '';

  useEffect(() => {
    lifecycle.claudeCodeFound?.().then(setClaudeCode, () => setClaudeCode(false));
  }, [lifecycle]);

  const act = async (work: () => Promise<unknown>, done: string) => {
    setSaid('');
    setFailed('');
    try {
      if ((await work()) !== null) setSaid(done);
    } catch (problem) {
      setFailed(problem instanceof Error ? problem.message : String(problem));
    }
  };
  const copy = () => navigator.clipboard.writeText(text);

  return (
    <DialogContent className="max-h-[92vh] max-w-4xl overflow-y-auto">
      <DialogHeader>
        <DialogTitle>{t('debug.title')}</DialogTitle>
        <DialogDescription>{t('debug.description')}</DialogDescription>
      </DialogHeader>

      <div className="grid gap-2">
        <Label htmlFor="debug-story">{t('debug.story')}</Label>
        <Textarea
          id="debug-story"
          rows={2}
          value={story}
          onChange={(event) => setStory(event.target.value)}
        />
      </div>

      {report.isPending && (
        <p className="flex items-center gap-2" role="status">
          <Loader2 className="h-4 w-4 animate-spin" />
          {t('debug.reading')}
        </p>
      )}
      {report.isError && (
        <p role="alert" className="text-destructive">
          {t('debug.noReport')} {report.error.message}
        </p>
      )}
      {text && (
        <>
          <pre
            // biome-ignore lint/a11y/noNoninteractiveTabindex: scrolled with the keyboard
            tabIndex={0}
            aria-label={t('debug.report')}
            className="max-h-[34vh] overflow-auto whitespace-pre-wrap break-words rounded-md border bg-card p-3 text-xs"
          >
            {text}
          </pre>
          <div className="flex flex-wrap gap-2">
            {SITES.map((site, index) => (
              <Button key={site.name} asChild variant={index ? 'outline' : 'default'}>
                <a
                  href={site.address}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => act(copy, t('debug.paste', { name: site.name }))}
                >
                  <ExternalLink />
                  {t('debug.open', { name: site.name })}
                </a>
              </Button>
            ))}
            {claudeCode && (
              <Button variant="outline" disabled={working} onClick={() => setAsking(true)}>
                <Wrench />
                {t('debug.claudeCode')}
              </Button>
            )}
            <Button variant="outline" onClick={() => act(copy, t('debug.copied'))}>
              <Copy />
              {t('debug.copy')}
            </Button>
            <Button
              variant="outline"
              onClick={() =>
                act(
                  () =>
                    filesystem.saveFile(
                      'voix-studio-report.md',
                      new Blob([text], { type: 'text/markdown' }),
                      [{ name: 'Markdown', extensions: ['md'] }],
                    ),
                  t('debug.saved'),
                )
              }
            >
              <Save />
              {t('debug.save')}
            </Button>
          </div>
        </>
      )}

      {asking && (
        <div className="grid gap-3 rounded-md border p-3">
          <p>{t('debug.claudeCodeAsk')}</p>
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={working}
              onClick={async () => {
                setWorking(true);
                await act(
                  async () => lifecycle.fixWithClaudeCode?.(text),
                  t('debug.claudeCodeOpened'),
                );
                setWorking(false);
                setAsking(false);
              }}
            >
              {working && <Loader2 className="animate-spin" />}
              {t(working ? 'debug.claudeCodeWorking' : 'debug.claudeCodeGo')}
            </Button>
            <Button variant="outline" disabled={working} onClick={() => setAsking(false)}>
              {t('common.cancel')}
            </Button>
          </div>
        </div>
      )}
      <p role="status" className="min-h-6 font-bold">
        {said}
      </p>
      {failed && (
        <p role="alert" className="text-destructive">
          {failed}
        </p>
      )}
    </DialogContent>
  );
}
