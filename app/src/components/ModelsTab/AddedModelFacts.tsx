import { ExternalLink } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { AddedModel } from '@/lib/api/types';
import { SUPPORTED_LANGUAGES } from '@/lib/constants/languages';

const languageName = (code: string) =>
  (SUPPORTED_LANGUAGES as Record<string, string>)[code] ?? code;

/** What an added model allows, as its own files and card say it. */
export function AddedModelFacts({ model }: { model: AddedModel }) {
  const { t } = useTranslation();
  const server = model.source === 'server';
  const names = model.voices.slice(0, 8).join(', ');
  const voices =
    model.voices.length > 8
      ? t('models.add.facts.moreVoices', { names, count: model.voices.length - 8 })
      : names;
  const facts: [string, React.ReactNode][] = [
    [t('models.add.facts.family'), server ? t('models.add.facts.server') : model.family],
    [
      t('models.add.facts.voice'),
      model.can === 'voices' ? voices : (
        <>
          {t(`models.add.facts.${model.can}`)}
          {!!voices && ` ${t('models.add.facts.alsoVoices', { voices })}`}
        </>
      ),
    ],
    [
      t('models.add.facts.languages'),
      model.languages.map(languageName).join(', ') || t('models.add.facts.notStated'),
    ],
  ];
  if (model.repo) {
    facts.unshift(
      [t('models.add.facts.author'), model.repo.split('/')[0]],
      [t('models.add.facts.repo'), model.repo],
    );
  }
  if (server) {
    facts.push([t('models.add.facts.address'), model.address]);
    if (model.has_key) facts.push([t('models.add.facts.key'), t('models.add.facts.keyKept')]);
  } else {
    facts.push([
      t('models.add.facts.size'),
      model.size_mb >= 1000
        ? `${(model.size_mb / 1000).toFixed(1)} GB`
        : `${model.size_mb} MB`,
    ]);
    if (model.folder && model.source === 'folder')
      facts.push([t('models.add.facts.folder'), model.folder]);
  }
  facts.push([
    t('models.add.facts.licence'),
    <span key="licence">
      {model.licence_url ? (
        <a
          href={model.licence_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 underline"
        >
          {model.licence ?? t('models.add.facts.notStated')}
          <ExternalLink className="h-3 w-3" aria-hidden />
        </a>
      ) : (
        (model.licence ?? t('models.add.facts.notStated'))
      )}
      {model.commercial_use === false && `. ${t('models.add.facts.nonCommercial')}`}
      {model.commercial_use == null && `. ${t('models.add.facts.checkLicence')}`}
    </span>,
  ]);

  return (
    <div className="space-y-3 text-sm">
      {model.source !== 'app' && (
        <p className="border border-input px-3 py-2 font-semibold">{t('models.add.notTested')}</p>
      )}
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5">
        {facts.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
