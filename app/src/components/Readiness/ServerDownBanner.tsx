import { useQueryClient } from '@tanstack/react-query';
import { Link } from '@tanstack/react-router';
import { RotateCw } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Problem } from '@/components/Studio/Result';
import { Button } from '@/components/ui/button';
import { useServerHealth } from '@/lib/hooks/useServer';
import { usePlatform } from '@/platform/PlatformContext';

/** Shown on every page while the backend can't be reached. */
export function ServerDownBanner() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { isError, isFetching, refetch } = useServerHealth();
  const platform = usePlatform();
  const [restarting, setRestarting] = useState(false);
  const [problem, setProblem] = useState('');
  if (!isError) return null;

  // Asking again is not enough when the engine has stopped: start it.
  const retry = async () => {
    setRestarting(true);
    setProblem('');
    try {
      if ((await refetch()).isError && platform.metadata.isTauri) {
        await platform.lifecycle.restartServer();
        await refetch();
      }
    } catch (error) {
      const msg = String(error);
      setProblem(msg.includes('already in use') ? t('readiness.serverDown.portTaken') : msg);
    } finally {
      setRestarting(false);
      queryClient.invalidateQueries();
    }
  };

  return (
    <div className="mb-4 mt-1">
      <Problem text={t('readiness.serverDown.title')} detail={problem}>
        <Button variant="outline" disabled={isFetching || restarting} onClick={retry}>
          <RotateCw className={isFetching || restarting ? 'animate-spin' : ''} />
          {t('readiness.serverDown.start')}
        </Button>
        <Button variant="outline" asChild>
          <Link to="/settings/logs">{t('readiness.serverDown.openLogs')}</Link>
        </Button>
      </Problem>
    </div>
  );
}
