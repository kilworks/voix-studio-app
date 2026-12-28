import { useMutation, useQueryClient } from '@tanstack/react-query';
import { FolderOpen, Loader2, Plus } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { DebugButton } from '@/components/DebugWithAi/DebugWithAi';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useToast } from '@/components/ui/use-toast';
import { apiClient } from '@/lib/api/client';
import type { AddedModel, AddModelRequest } from '@/lib/api/types';
import { READINESS_QUERY_KEY } from '@/lib/hooks/useReadiness';
import { usePlatform } from '@/platform/PlatformContext';
import { AddedModelFacts } from './AddedModelFacts';

const SOURCES = ['hub', 'folder', 'server'] as const;
const EMPTY = {
  hub: '',
  folder: '',
  server: 'http://127.0.0.1:8000',
  name: '',
  model: '',
  voices: '',
  copies: false,
  key: '',
};

export function AddModel() {
  const { t } = useTranslation();
  const { toast } = useToast();
  const platform = usePlatform();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<AddModelRequest['source']>('hub');
  const [fields, setFields] = useState(EMPTY);
  const [accepted, setAccepted] = useState(false);
  const set = (changes: Partial<typeof EMPTY>) => {
    setFields((before) => ({ ...before, ...changes }));
    look.reset();
  };
  const request: AddModelRequest = {
    source,
    place: fields[source].trim(),
    ...(source === 'server' && {
      name: fields.name,
      model: fields.model,
      voices: fields.voices,
      copies: fields.copies,
    }),
  };

  const look = useMutation({ mutationFn: () => apiClient.lookAtModel(request) });
  const add = useMutation({
    mutationFn: (found: AddedModel) =>
      apiClient.addModel(
        { ...request, revision: found.revision ?? undefined, leaving_accepted: accepted },
        source === 'server' ? fields.key.trim() : undefined,
      ),
    onSuccess: (model) => {
      for (const queryKey of [['modelStatus'], ['activeTasks'], READINESS_QUERY_KEY])
        queryClient.invalidateQueries({ queryKey });
      toast({
        title: t(model.source === 'hub' ? 'models.add.downloading' : 'models.add.added', {
          name: model.name,
        }),
      });
      show(false);
    },
  });
  const found = look.data;
  const error = add.error ?? look.error;

  function again() {
    look.reset();
    add.reset();
    setAccepted(false);
  }
  function show(next: boolean) {
    setOpen(next);
    again();
    if (!next) setFields(EMPTY);
  }
  async function pick() {
    try {
      const folder = await platform.filesystem.pickDirectory(t('models.add.folder.choose'));
      if (folder) set({ folder });
    } catch (error) {
      console.error('Choosing the folder of a model failed', error);
      toast({ title: t('models.toast.pickerFailed'), variant: 'destructive' });
    }
  }
  const field = (key: 'hub' | 'folder' | 'server' | 'name' | 'model' | 'voices' | 'key', label: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`add-model-${key}`}>{t(`models.add.${label}.label`)}</Label>
      <Input
        id={`add-model-${key}`}
        value={fields[key]}
        placeholder={t(`models.add.${label}.example`)}
        onChange={(e) => set({ [key]: e.target.value })}
        type={key === 'key' ? 'password' : 'text'}
        autoComplete={key === 'key' ? 'new-password' : 'off'}
        spellCheck={false}
      />
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={show}>
      <DialogTrigger asChild>
        <Button variant="outline">
          <Plus className="mr-2 h-4 w-4" aria-hidden />
          {t('models.add.button')}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{found ? found.name : t('models.add.button')}</DialogTitle>
          <DialogDescription>
            {!found
              ? t('models.add.hint')
              : t(source === 'server' ? 'models.add.checkHintServer' : 'models.add.checkHint')}
          </DialogDescription>
        </DialogHeader>

        {found ? (
          <div className="space-y-4">
            <AddedModelFacts model={found} />
            {found.leaves_pc && (
              <div className="space-y-3 border border-destructive px-3 py-2 text-sm">
                <p>
                  {t(found.can === 'copy' ? 'models.add.leavesCopy' : 'models.add.leaves', {
                    address: found.address,
                  })}
                  {!!fields.key.trim() && ` ${t('models.add.leavesKey')}`}
                  {found.address?.startsWith('http:') && ` ${t('models.add.leavesOpen')}`}
                </p>
                <div className="flex items-start gap-2">
                  <Checkbox id="add-model-leaves" checked={accepted} onCheckedChange={setAccepted} />
                  <Label htmlFor="add-model-leaves">{t('models.add.leavesAccept')}</Label>
                </div>
              </div>
            )}
          </div>
        ) : (
          <form
            id="add-model"
            onSubmit={(e) => {
              e.preventDefault();
              if (request.place) look.mutate();
            }}
          >
            <Tabs
              value={source}
              onValueChange={(value) => {
                setSource(value as AddModelRequest['source']);
                again();
              }}
            >
              <TabsList className="grid w-full grid-cols-3">
                {SOURCES.map((value) => (
                  <TabsTrigger key={value} value={value}>
                    {t(`models.add.${value}.tab`)}
                  </TabsTrigger>
                ))}
              </TabsList>
              <TabsContent value="hub" className="space-y-3 pt-2">
                {field('hub', 'hub')}
                <p className="text-sm text-muted-foreground">{t('models.add.families')}</p>
              </TabsContent>
              <TabsContent value="folder" className="space-y-3 pt-2">
                <div className="flex items-end gap-2">
                  <div className="flex-1">{field('folder', 'folder')}</div>
                  {platform.metadata.isTauri && (
                    <Button type="button" variant="outline" onClick={pick}>
                      <FolderOpen className="mr-2 h-4 w-4" aria-hidden />
                      {t('models.add.folder.choose')}
                    </Button>
                  )}
                </div>
                <p className="text-sm text-muted-foreground">
                  {t('models.add.folder.kept')} {t('models.add.families')}
                </p>
              </TabsContent>
              <TabsContent value="server" className="space-y-3 pt-2">
                <p className="text-sm text-muted-foreground">{t('models.add.server.hint')}</p>
                {field('server', 'server')}
                {field('model', 'model')}
                {field('voices', 'voices')}
                <div className="flex items-start gap-2">
                  <Checkbox
                    id="add-model-copies"
                    checked={fields.copies}
                    onCheckedChange={(copies) => set({ copies })}
                  />
                  <div className="space-y-1">
                    <Label htmlFor="add-model-copies">{t('models.add.copies.label')}</Label>
                    <p className="text-sm text-muted-foreground">{t('models.add.copies.hint')}</p>
                  </div>
                </div>
                {field('key', 'key')}
                <p className="text-sm text-muted-foreground">{t('models.add.key.hint')}</p>
                {field('name', 'name')}
              </TabsContent>
            </Tabs>
          </form>
        )}

        {error && (
          <p role="alert" className="border border-destructive px-3 py-2 text-sm">
            {error.message} <DebugButton error={error.message} />
          </p>
        )}
        {!found && source !== 'server' && (
          <details open={!!error} className="text-sm">
            <summary className="cursor-pointer font-semibold">{t('models.add.guide.title')}</summary>
            <ol className="list-decimal space-y-1 pl-5 pt-2 text-muted-foreground">
              <li>{t('models.add.guide.start')}</li>
              <li>{t('models.add.guide.add')}</li>
              <li>{t('models.add.guide.voice')}</li>
            </ol>
          </details>
        )}

        <div className="flex justify-end gap-2">
          {found ? (
            <>
              <Button variant="outline" onClick={again} disabled={add.isPending}>
                {t('common.back')}
              </Button>
              <Button
                onClick={() => add.mutate(found)}
                disabled={add.isPending || (found.leaves_pc && !accepted)}
                aria-busy={add.isPending}
              >
                {add.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />}
                {t(found.source === 'hub' ? 'models.add.confirmDownload' : 'models.add.confirm')}
              </Button>
            </>
          ) : (
            <Button
              type="submit"
              form="add-model"
              disabled={!request.place || look.isPending}
              aria-busy={look.isPending}
            >
              {look.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />}
              {t('models.add.look')}
            </Button>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
