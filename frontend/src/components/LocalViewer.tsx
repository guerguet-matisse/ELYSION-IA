import type { Source } from '../types'
import { Icon, Modal } from './ui'

/** Source « fichier de votre PC » : ELYSION ne conserve pas son contenu, seulement son emplacement. */
export function LocalViewer({ s, onClose }: { s: Source; onClose: () => void }) {
  const rel = s.path.includes(' — ') ? s.path.split(' — ').slice(1).join(' — ') : s.path
  return (
    <Modal title={s.title} onClose={onClose}>
      <div className="flex items-start gap-3 text-sm">
        <Icon name="pc" className="mt-0.5 size-5 shrink-0 text-violet-500" />
        <div>
          <p>Fichier de votre PC <b>{s.device}</b> :</p>
          <p className="mt-1 break-all font-mono text-xs text-zinc-500" aria-label="Emplacement">{rel}</p>
          <p className="mt-3 text-zinc-500">Le passage a servi à cette réponse puis a été oublié : ELYSION ne conserve pas le contenu de vos fichiers personnels. Ouvrez le fichier sur votre PC pour le consulter.</p>
        </div>
      </div>
    </Modal>
  )
}
