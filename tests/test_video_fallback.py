from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src-tauri/engine'))
from video_extraction import resolve_youtube_fallback, resolve_embedded_video_evidence

class Page: pass
page=Page()
base=dict(error=RuntimeError('no captions'),page=page,state={},frame_map={},kinematics=object(),video_id='abcdefghijk',model='test',stop_event=None,vision_enabled=True,transcript='',images=[],open_builtin=lambda *args: False,observe=lambda:(page,{},{}),transcribe=lambda *args:'',start_playback=lambda *args:None,capture_frames=lambda *args:[],wait_passage=lambda p:None,capture_passage=lambda p:['screen'])
# Built-in LMS transcript takes priority over local audio and screenshots.
called=[]
result=resolve_youtube_fallback(**(base|{'open_builtin':lambda *args:True,'observe':lambda:(page,{'left_passage_pane':'LMS transcript'},{}),'transcribe':lambda *args:called.append('audio')}))
assert result[3]=='LMS transcript' and result[5] is False and called==[]
# Local audio is preferred over visual-only fallback.
result=resolve_youtube_fallback(**(base|{'transcribe':lambda *args:'hello audio'}))
assert 'hello audio' in result[3] and result[5] is False
# Missing audio falls back to sampled video frames.
result=resolve_youtube_fallback(**(base|{'capture_frames':lambda *args:['frame1']}))
assert result[4]==['frame1'] and result[5] is True
# Missing video frames falls back to passage screenshots, without lesson skip.
result=resolve_youtube_fallback(**base)
assert result[4]==['screen'] and result[5] is True
# Failed screenshots preserve the original images and do not raise.
result=resolve_youtube_fallback(**(base|{'images':['previous'],'capture_passage':lambda p: (_ for _ in ()).throw(RuntimeError('capture failed'))}))
assert result[4]==['previous'] and result[5] is True
# Embedded audio and visual fallback, including no-vision preservation.
result=resolve_embedded_video_evidence(page=page,model='test',stop_event=None,vision_enabled=True,existing_images=['old'],transcribe=lambda *args:'narration',capture_frames=lambda *args:['embedded'])
assert 'narration' in result[0] and result[1]==['embedded'] and result[2] is True
result=resolve_embedded_video_evidence(page=page,model='test',stop_event=None,vision_enabled=False,existing_images=['old'],transcribe=lambda *args:(_ for _ in ()).throw(RuntimeError('no audio')),capture_frames=lambda *args: (_ for _ in ()).throw(AssertionError('must not capture')))
assert 'unavailable' in result[0] and result[1]==['old']
print('PASS: 7 video fallback paths')
