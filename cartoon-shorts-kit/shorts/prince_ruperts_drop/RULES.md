# Production Rules — Prince Rupert's Drop (`prince_ruperts_drop`)

1. Language: Hinglish narration (`hi-IN-MadhurNeural` or user voice recording in `voice_hi.mp3`). All world signs stay in English.
2. Characters are 2D flat cards on 3D skeletons (`../../kit/character/`). Face always to camera; no 3D volumetric puppets.
3. No grey shadows; use coloured shadows matched to workshop lighting.
4. Keep depth of field, motion blur, and film grain disabled (`sharp everywhere`).
5. Contact checks (`checks.ts`): hands on hammer/tweezers/anvil gap <= 1.0 cm, bite <= 3.0 mm; planted feet slide <= 2.0 mm/f.
6. Camera stays moving on every beat (`STILL <= 8%`), fov ~85-90° (vertical), 0 NaN frames, clean cuts only on scene/scale beats.
7. Last shot loops cleanly back to frame 0 (fresh intact glass drop + iron hammer on the anvil).
