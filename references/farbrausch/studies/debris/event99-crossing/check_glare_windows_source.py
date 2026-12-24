"""One private actual prospective Event99 proof, no shader or package output."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
from time import monotonic

import glare_windows_source as proof

SAMPLE='samples/debris-village-study'
STUDY='references/farbrausch/studies/debris/event99-crossing'
MASTER='debris-village-study.nwgraph'
WANT=((2585356,2820388),(9871361,10341426))
CLIP='''node event99 nw.film.clip@1.0.0 frequency=initialization residency=logical
  param duration 235032
  param label "Crossing (Event 99, selected source layers)"
  param local_start 0
  param production crossing-99.nwgraph
  input previous event37.out
'''


def require(ok,message):
    if not ok:
        raise ValueError(message)


def refused(action,want):
    try:
        action()
    except (ValueError,RuntimeError) as error:
        require(want in str(error),f'wrong rejection: {error}, wanted {want}')
    else:
        raise ValueError(f'not rejected: {want}')


def candidate(repo,temp):
    sample=repo/SAMPLE
    original=(sample/MASTER).read_bytes()
    require(sha256(original).hexdigest()=='8800b42466939679dc737f707f9b52c12401f9f967707d7b2db00126e930ef1a', 'expected pinned 28-cut Event115 master')
    old=original.decode()
    score=json.loads((sample/'silent-clock.song.json').read_bytes())
    require(score['duration_ticks']==10106394 and all(row['gain']==0 for row in score['instruments']), 'original silent master diverged')
    score['duration_ticks']+=235032
    song_bytes=json.dumps(score,sort_keys=True,separators=(',',':')).encode()
    (temp/'silent-clock.song.json').write_bytes(song_bytes)
    audio=proof.nw13_audio.compile_to_nwas(score,max_encoded_bytes=proof.nwp.MAX_SECTION_BYTES)
    raw=old.replace('91cb38833e017f9a84533262e4b0f118192e04f8391a5d1fdf3b3dc7fbdb25df',sha256(audio).hexdigest())
    before='  input previous event37.out\nnode event115 '
    require(raw.count(before)==1,'did not find exact insertion before Event82')
    raw=raw.replace(before,'  input previous event99.out\n'+CLIP+'node event115 ')
    v1=next(line for line in raw.split('\n') if line.startswith('  param glare '))
    value=dict(version=2,owner=10441,**{'pass':31},flags=0,threshold=128,tint=(160,224,255),
               radii_f32=(1008981772,1000593160),gains_f32=(1068498944,1068498944),smooth_f32=1061158912,
               intervals=WANT)
    v2=proof.DIRECTIVE+json.dumps(value,separators=(',',':')).replace('"','\\"')+'"'
    require(raw.count(v1)==1 and len(v2)<=proof.limit(2),'canonical raw bound calculation does not cover the expected fixture')
    raw=raw.replace(v1,v2)
    for key in ('tumble-source.nwgraph','hund-source.nwgraph'):
        (temp/key).write_bytes((sample/key).read_bytes())
    crossing=(repo/STUDY/'side-shell.nwgraph').read_bytes()
    (temp/'crossing-99.nwgraph').write_bytes(crossing)
    return raw,v1,v2


def check(repo):
    with TemporaryDirectory(prefix='nodewerk-event99-source-proof-') as name:
        directory=Path(name)
        raw,v1,v2=candidate(repo,directory)
        path=directory/MASTER
        start=monotonic()
        validated=proof.source_proof(path,raw)
        elapsed=monotonic()-start
        require(validated['windows']==WANT and validated['primary_cue_count']==29
                and validated['score_end']==10341426 and [row['node'] for row in validated['selected']]==['event99','tumble_source','hund_source'], 'unexpected actual draft window ownership')
        require(validated['selected'][0]['end']==2820388 and validated['selected'][1]['begin']==9871361 and validated['selected'][-1]['end']==10341426,'wrong eligible half-open closure')
        rejected=[]
        sentinel=AssertionError('forbidden call before lexical refusal')
        with patch.object(proof.compiler,'parse_graph_text',side_effect=sentinel):
            for broken,why in (
                (raw.replace(v2,v2+'\n'+v2),'duplicate or mixed'),
                (raw.replace(v2,v2+'\n'+v1),'duplicate or mixed'),
                (raw.replace(v2,v1+'\n'+v2),'duplicate or mixed'),
                (raw.replace(v2,'  "param" "glare_windows" "'+'x'*5000+'"'),'noncanonical'),
                (raw.replace(v2,v2.replace('  param',' '*65536+'param')),'noncanonical'),
                (raw.replace(v2,proof.DIRECTIVE+'x'*(proof.limit(proof.nwp.MAX_RECORD_COUNT)+1)+'"\n'+v2),'record bound'),
                (raw.replace('nw.film.compose@2.0.0','nw.film.compose@1.0.0'),'compose@2 root'),
                (raw.replace(v2+'\n','').replace('  param duration 352549',v2+'\n  param duration 352549',1),'compose@2 root'),
            ):
                refused(lambda:proof.source_proof(path,broken),why);rejected.append(why)
        with patch.object(proof,'selected_reader',side_effect=AssertionError('child materialization precedes interval closure')):
            for replacement,why in (
                (v2.replace('2820388','2820387'),'bisects'),
                (v2.replace('2585356','2585357'),'begin on a complete cue boundary'),
                (v2.replace('10341426','10341427'),'exceeds the connected score clock'),
                (v2.replace('9871361','2820388'),'separated'),
                (v2.replace('10441','0'*11),'leading zero'),
                (v2.replace('1061158912','4294967296'),'outside the closed type'),
                (v2.replace('9871361','9871361.0'),'closed canonical schema'),
                (v2.replace('1061158912','1061158912\\x20'),'closed canonical schema'),
                (v2.replace('1061158912','1061158911'),'pinned source owner/controls'),
                (v2.replace('[9871361,10341426]', '[9871361,10341426],'+'[20000000,20000001],'*27+'[21000000,21000001]'),'window'),
            ):
                if why is None:
                    continue
                refused(lambda:proof.source_proof(path,raw.replace(v2,replacement)),why);rejected.append(why)
            offset=raw.replace(
                '  param local_start 0\n  param production crossing-99.nwgraph','  param local_start 1\n  param production crossing-99.nwgraph')
            refused(lambda:proof.source_proof(path,offset),'child crop');rejected.append('child crop')
            alternate=raw.replace('crossing-99.nwgraph','crossing-99.production.json')
            refused(lambda:proof.source_proof(path,alternate),'non-saved owner');rejected.append('non-saved owner')
        # Preserve ordinary reader behavior on the untouched V1 bytes; the
        # actual shared no-copy ordinary controls run in the paired test.
        original=(repo/SAMPLE/MASTER).read_text()
        old,diagnostics=proof.compiler.parse_graph_text(original,source_name=str(repo/SAMPLE/MASTER),_defer_source_admission=True)
        require(old is not None and not diagnostics and old.nodes['sequence'].params['glare'],'baseline V1 rejected')
        validated.update(private_negative_controls=rejected,baseline_v1_glare_present=True,private_elapsed_seconds=elapsed)
        return validated


def main():
    parser=ArgumentParser();parser.add_argument('repo',type=Path);args=parser.parse_args()
    print(json.dumps(check(args.repo.resolve()),indent=2,sort_keys=True))


if __name__=='__main__':
    main()
