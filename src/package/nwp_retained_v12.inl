struct RetainedV12Sidecars {
    retained_v12_detail::Pose pose;
    spatialwire::Shape post;
    std::array<std::uint32_t,8u> shell_levels{}, shell_aliases{};
    std::array<double,8u> radius{};
    std::array<bool,8u> factored{};
    std::vector<std::uint32_t> uploads;
};

bool RetainedV12SidecarType(std::string_view type) {
    return RetainedV12PayloadLimit(type) || IsRetainedShellImageType(type) || type == kRetainedSpatialType;
}

bool ReadRetainedV12Sidecars(const Package& package,RetainedV12Shape& shape,RetainedV12Sidecars& data,
                            const RetainedResources& resources,std::set<std::uint32_t>& all_uploads) {
    using namespace retained_v12_detail;
    const auto& h=shape.window;
    std::set<std::uint32_t> geometry;
    double inward_support=0.0, inward_radius=0.0;
    const ParameterRecord* pose=nullptr;
    for(const auto& p:package.parameters) {
        if(!RetainedV12SidecarType(p.type))continue;
        if(p.value.size()<20u)return false;
        const auto owner=ReadU32(p.value.data()+(p.type==kRetainedSpatialType?16u:8u));
        if(owner!=h.table)continue;
        const auto rid=p.parameter_id;
        if(!RetainedV12Parameter(p)||!resources.count(rid)||resources.at(rid)->size_bytes!=p.value.size()||
            !all_uploads.insert(rid).second||
            std::count_if(package.parameters.begin(),package.parameters.end(),[&](const auto& other){return other.name==p.name;})!=1)
            return false;
        data.uploads.push_back(rid);
        const auto& r=*resources.at(rid);
        if(p.type==kRetainedSpatialType) {
            if(data.post.resource||!IsRetainedSpatialResource(r)||r.pass_family!=kRetainedInitV12||
                !spatialwire::Decode(p.value,data.post)||data.post.resource!=h.spatial_resource||data.post.resource!=rid||
                data.post.width!=h.storage_width||data.post.height!=h.storage_height||
                data.post.active_width!=h.active_width||data.post.active_height!=h.active_height)return false;
            continue;
        }
        if(RetainedV12PayloadType(r)!=p.type)return false;
        if(p.type==kRetainedProceduralTablesTypeV12) {
            const auto ordinal=ReadU32(p.value.data()+12u);
            if(ordinal>=shape.geometry.size()||shape.geometry_tables[ordinal]!=rid)return false;
            continue;
        }
        if(p.type==kRetainedPoseTypeV12) {
            if(pose||rid!=shape.pose_recipe||!ReadPose(p,shape,data.pose))return false;
            pose=&p;continue;
        }
        const auto ordinal=ReadU32(p.value.data()+12u);
        if(p.type==kRetainedImageTypeV12||p.type==kRetainedDotsRecipeType) {
            if(ordinal>=shape.images.size())return false;
            auto& im=shape.images[ordinal];
            if(im.recipe||((p.type==kRetainedDotsRecipeType)!=(im.kind==2u)))return false;
            im.recipe=rid;
            if(im.kind==2u) {
                dotswire::Shape dot;
                if(!dotswire::Decode(p.value,dot)||dot.width!=im.width||dot.height!=im.height)return false;
                const auto area=im.width*im.height;
                im.stages={{"RetainedV10DotsClear15CS",area},{"RetainedV10DotsScatter15CS",1u},{"RetainedImageStore15CS",area}};
                for(auto n=im.width/2u;n;n/=2u)im.stages.emplace_back("RetainedImageMip15CS",n*n);
            } else if(!Image(p,h.table,ordinal,im))return false;
            continue;
        }
        if(ordinal>=shape.geometry.size()||shape.geometry[ordinal].recipe!=rid||
            !geometry.insert(ordinal).second)return false;
        const auto kind=shape.geometry[ordinal].version;
        if(kind==3u||kind==5u) {
            if((kind==3u&&p.type!=kRetainedShellRecipeType)||(kind==5u&&p.type!=kRetainedOutwardTypeV12))return false;
            double support=0.0;
            if(!Shell(p,shape,ordinal,data.shell_levels[ordinal],data.shell_aliases[ordinal],data.radius[ordinal],support))return false;
            if(kind==3u){inward_support=support;inward_radius=data.radius[ordinal];}
        }else {
            const ParameterRecord* bank=nullptr;
            if(kind==6u) {
                const auto bank_id=shape.geometry_tables[ordinal];
                const auto found=std::find_if(package.parameters.begin(),package.parameters.end(),[&](const auto& q){
                    return q.parameter_id==bank_id&&q.type==kRetainedProceduralTablesTypeV12;
                });
                if(found==package.parameters.end())return false;
                bank=&*found;
            }
            if(p.type!=kRetainedProceduralTypeV12||!retained_v12_detail::Geometry(p,shape,ordinal,
                        data.factored[ordinal],data.radius[ordinal],bank))return false;
        }
    }
    for(auto bank:shape.geometry_tables)
        if(bank&&std::find(data.uploads.begin(),data.uploads.end(),bank)==data.uploads.end())return false;
    if(!data.post.resource||!pose||geometry.size()!=shape.geometry.size()||
        std::any_of(shape.images.begin(),shape.images.end(),[](const auto& im){return !im.recipe;}))return false;
    for(const auto& batch:shape.batches) {
        const auto kind=shape.geometry[batch.geometry].version;
        const auto radius=data.radius[batch.geometry];
        bool uses_static=false;
        for(auto i=batch.first;i<batch.first+batch.count;++i) {
            const auto [mode,index]=shape.palette[i];
            uses_static=uses_static||mode==2u;
            if(mode==1u&&!ModelSupport(data.pose.models[index-1u],radius))return false;
        }
        if(uses_static!=data.factored[batch.geometry]||(kind!=3u&&radius>128.0))return false;
    }
    const auto value=[&](std::uint32_t at){return double(Float(ReadU32(pose->value.data()+4u*at)));};
    const auto eye=filmwire::VectorNorm3(data.pose.camera[0],data.pose.camera[1],data.pose.camera[2])+1.0;
    const auto zx=value(18u),zy=value(19u),cx=value(20u),cy=value(21u);
    const auto ray=filmwire::VectorNorm3((1.0+std::abs(cx)+1.0/h.active_width)/zx,
                                         (1.0+std::abs(cy)+1.0/h.active_height)/zy,1.0);
    const auto offset=std::hypot((1.0+1.0/h.active_width)/zx,(1.0+1.0/h.active_height)/zy)+1.0;
    const auto far=(1.0+0x1p-15)*(129.0+eye)+1.0;
    const auto near=((1.0-0x1p-15)*(inward_support-eye)-offset)/ray;
    return eye+129.0<inward_support&&(1.0+0x1p-15)*(inward_radius+eye)*(std::max)({zx,zy,1.0})<1048576.0&&
        near>far&&value(17u)*(1.0/far-1.0/near)>2.0*0x1p-19;
}

struct RetainedV12Live {
    RetainedSurfaceIds maps;
    std::uint32_t attenuation=0u, attributes=0u, poses=0u, work_a=0u, work_b=0u;
};

bool RetainedV12Init(const Package& package,RetainedProgram& p,const RetainedV12Shape& shape,
                    const RetainedV12Sidecars& side,const std::vector<RetainedRow>& rows,
                    const RetainedCreation& created,const std::map<std::uint32_t,std::size_t>& uploads,
                    std::size_t& begin,RetainedV12Live& live) {
    using T=RasterType;
    const auto& h=shape.window;
    auto& ids=live.maps;
    auto table=h.table, vb=rows.front().vertex, ib=rows.front().index;
    live.poses=rows.front().pose;
    auto bind=[&](std::uint32_t local,std::uint32_t actual,std::uint32_t slot,std::uint64_t size) {
        return ids.Resource(local,actual)&&p.Storage(actual,p.InitFamily(),slot,size);
    };
    if(!bind(10u,table,8u,4ull*h.words)||!bind(12u,vb,2u,96ull*h.stored_triangles)||
        !bind(13u,ib,3u,12ull*h.stored_triangles)||!bind(15u,live.poses,22u,64ull*h.model_count)||
        side.pose.result!=live.poses||!bind(124u,shape.image_a,5u,8388608u)||!bind(125u,shape.image_b,6u,8388608u))return false;
    const auto& init=package.initialization;
    const auto found=std::find_if(init.begin(),init.end(),[&](const auto& op){
        return RasterExact(op,"init.set_descriptor_table",{{T::U32,0u},{T::String,0u,"cbv_srv_uav"},{T::ResourceRef,table}});});
    if(found==init.begin()||found==init.end())return false;
    begin=static_cast<std::size_t>(found-init.begin()-1u);
    RetainedCursor cursor{init,begin,init.size(),p};
    std::uint32_t arguments=0u,attenuation_root=0u,procedural_root=0u,shell_root=0u;
    for(const auto& r:rows) {
        auto buffer=r.arguments;
        if(!bind(1000u+r.id,buffer,7u,20u)||!cursor.InitCompute("RetainedV12ArgsCS",arguments,
            {{"draw_table","srv",8u,table},{"arguments","uav",0u,buffer}},1u,1u))return false;
    }
    if(!ids.Root(50u,arguments)||!cursor.InitCompute("RetainedAttenuationCS",attenuation_root,
       {{"attenuation","uav",0u,live.attenuation}},32768u)||!ids.Root(52u,attenuation_root)||
       !bind(11u,live.attenuation,1u,131072u))return false;
    for(auto i=0u;i<shape.geometry.size();++i) {
        const auto& g=shape.geometry[i];auto recipe=g.recipe;
        const auto* descriptor=p.resources.at(recipe);
        if(!bind(150u+i,recipe,(g.version==4u||g.version==6u)?14u:15u,descriptor->size_bytes))return false;
        if(g.version==4u) {
            if(!cursor.InitCompute("RetainedV12ProceduralGeometryCS",procedural_root,
                {{"vertices","uav",0u,vb},{"indices","uav",1u,ib},{"attributes","uav",2u,live.attributes},
                 {"draw_table","srv",8u,table},{"procedural_geometry_recipe","srv",0u,recipe}},g.vertices)||
                !ids.Root(51u,procedural_root)||!bind(14u,live.attributes,21u,80ull*shape.static_rows))return false;
        }else if(g.version==6u) {
            auto bank=shape.geometry_tables[i];
            if(!p.resources.count(bank)||!bind(180u+i,bank,23u,p.resources.at(bank)->size_bytes)||
               !cursor.InitCompute("RetainedV12ProceduralGeometryTableCS",procedural_root,
                {{"vertices","uav",0u,vb},{"indices","uav",1u,ib},{"attributes","uav",2u,live.attributes},
                 {"draw_table","srv",8u,table},{"procedural_geometry_recipe","srv",0u,recipe},
                 {"procedural_geometry_tables","srv",1u,bank}},g.vertices)||
               !ids.Root(53u,procedural_root)||!bind(14u,live.attributes,21u,80ull*shape.static_rows))return false;
            const auto& root=*p.roots.at(procedural_root);
            if(root.blob!=MakeRootSignatureBlob(root.family,root.bindings))return false;
        }else {
            auto shell=[&](std::string_view entry,std::uint32_t& a,std::uint32_t& b,std::uint32_t count){
                return cursor.InitCompute(entry,shell_root,{{"vertices","uav",0u,vb},{"indices","uav",1u,ib},
                    {"shell_input","uav",2u,a},{"shell_output","uav",3u,b},{"draw_table","srv",8u,table},
                    {"subdivided_shell_recipe","srv",0u,recipe}},count);
            };
            if(!shell("RetainedV10ShellSeedCS",live.work_b,live.work_a,2u*side.shell_aliases[i])||
                !ids.Root(54u,shell_root))return false;
            auto a=live.work_a,b=live.work_b;
            for(auto j=1u;j<=side.shell_levels[i];++j) {
                const auto k=(1u<<j)+1u;
                if(!shell("RetainedV10ShellStep"+std::to_string(j)+"CS",a,b,12u*k*k))return false;
                std::swap(a,b);
            }
            if(!shell(g.version==3u?"RetainedV10ShellEmitCS":"RetainedV12OutwardEmitCS",a,b,g.vertices))return false;
        }
    }
    const auto alias_count=*std::max_element(side.shell_aliases.begin(),side.shell_aliases.end());
    if(!bind(174u,live.work_a,16u,32ull*alias_count)||!bind(175u,live.work_b,17u,32ull*alias_count))return false;
    constexpr std::array<std::uint32_t,8> image_recipes{160u,161u,162u,163u,164u,165u,167u,168u};
    for(auto i=0u;i<shape.images.size();++i) {
        const auto& image=shape.images[i];
        auto a=shape.image_a,b=shape.image_b,destination=image.id,recipe=image.recipe;
        std::uint64_t texels=0u;
        for(auto n=image.width;n;n/=2u)texels+=std::uint64_t{n}*n;
        if(!bind(100u+3u*i,destination,4u,4u*texels)||
            !bind(image_recipes[i],recipe,18u,p.resources.at(recipe)->size_bytes))return false;
        std::uint32_t root=0u,fade=0u;
        if(!cursor.Root("init",p.InitFamily(),false,root,{{"image_work_a","uav",6u,a},{"image_work_b","uav",7u,b},
            {"image","uav",8u,destination},{image.kind==2u?"ordered_dots_recipe":"retained_image_recipe","srv",0u,recipe}})||
            !ids.Root(60u+i,root))return false;
        for(const auto& [entry,count]:image.stages) {
            const auto threads=entry=="RetainedV10DotsScatter15CS"?1u:64u;
            if(!cursor.Dispatch("init",p.InitFamily(),entry,root,(count+threads-1u)/threads,1u,threads,1u,
                entry=="RetainedImageProgramFadeCS"?&fade:nullptr))return false;
        }
    }
    if(!bind(172u,shape.pose_recipe,20u,p.resources.at(shape.pose_recipe)->size_bytes)||
        !bind(166u,h.spatial_resource,9u,p.resources.at(h.spatial_resource)->size_bytes))return false;
    for(auto rid:side.uploads) {
        if(!uploads.count(rid)||!created.resources.count(rid)||created.resources.at(rid)>=uploads.at(rid)||uploads.at(rid)>=begin)return false;
        p.proof.initialization.insert(uploads.at(rid));
    }
    if(!uploads.count(table)||uploads.at(table)>=begin)return false;
    p.proof.initialization.insert(uploads.at(table));
    for(auto at=begin;at<cursor.pos;++at)p.proof.initialization.insert(at);
    return true;
}

bool RetainedV12Frame(const Package& package,RetainedProgram& p,const RetainedV12Shape& shape,
                     const RetainedV12Sidecars& data,const std::vector<RetainedRow>& rows,
                     RetainedV12Live& live,std::size_t begin,std::size_t end) {
    using T=RasterType;
    const auto& h=shape.window;
    const auto& frame=package.frame;
    auto& ids=live.maps;
    auto table=h.table,clock=1u,output=2u;
    auto pose_recipe=shape.pose_recipe;
    std::uint32_t pose_root=0u;
    RetainedCursor cursor{frame,begin,end,p};
    if(!cursor.Exact("frame.set_timeline",{{T::U32,1u},{T::U64,0u}})||!cursor.Barrier(14u,table)||
        !cursor.Root("frame",p.OutputFamily(),false,pose_root,
            {{"time","cbv",0u,clock},{"frame_pose_recipe","srv",0u,pose_recipe},{"poses","uav",0u,live.poses}})||
        !ids.Root(55u,pose_root)||!cursor.Barrier(4u,live.poses)||
        !cursor.Dispatch("frame",p.OutputFamily(),"RetainedV12FramePoseCS",pose_root,1u,1u,1u,1u)||
        !cursor.Barrier(14u,live.poses)||!cursor.Barrier(14u,live.attributes))return false;
    const auto casters=std::popcount(h.caster_mask), shadows=std::popcount(h.shadow_mask);
    if(!casters||!shadows||6u*shadows*casters>=rows.size())return false;
    std::array<std::uint32_t,24u> depths{};
    std::set<std::uint32_t> sampled;
    const auto shadow_color=rows.front().color;
    auto color=rows[6u*shadows*casters].color, main_depth=rows[6u*shadows*casters].depth;
    const auto storage=[&](auto id,auto slot,auto w,auto height) {
        const auto* r=p.Storage(id,p.SurfaceFamily(),slot,4ull*w*height);
        return r&&r->width==w&&r->height==height;
    };
    if(!ids.Resource(20u,color)||!ids.Resource(21u,main_depth)||!ids.Resource(22u,shadow_color)||
        !storage(shadow_color,2u,512u,512u)||!storage(color,0u,h.storage_width,h.storage_height)||
        !storage(main_depth,1u,h.storage_width,h.storage_height))return false;
    auto draw=[&](const RetainedRow& row){
        auto root=row.root,image=row.retained;
        std::vector<RetainedView> views{{"time","cbv",0u,clock},{"draw_table","srv",8u,table},
                                       {"poses","srv",9u,live.poses},{"attributes","srv",10u,live.attributes}};
        std::uint32_t local=row.role==1u?81u:80u;
        if(row.role==3u) {
            views.push_back({"attenuation","srv",1u,live.attenuation});
            const auto bitmap=1u<<(row.light-1u);
            const auto dense=std::popcount(h.shadow_mask&(bitmap-1u));
            local=82u;
            if(h.shadow_mask&bitmap) {
                local=83u+dense;
                constexpr std::string_view names[]{"shadow0","shadow1","shadow2","shadow3","shadow4","shadow5"};
                for(auto i=0u;i<6u;++i)views.push_back({names[i],"srv",2u+i,depths[6u*dense+i]});
            }
        }else if(row.role==4u||row.role==6u) {
            if(sampled.insert(image).second&&!cursor.Barrier(8u,image))return false;
            views.push_back({"image","srv",1u,image});
            constexpr std::array<std::uint32_t,8u> roots{90u,91u,92u,93u,94u,95u,101u,102u};
            local=roots[row.image];
        }
        return ids.Root(local,root)&&cursor.RootViews("frame",p.SurfaceFamily(),true,root,views)&&cursor.Draw("frame",row);
    };
    auto at=0u;
    for(auto face=0u;face<6u*shadows;++face) {
        const auto& first=rows[at];
        depths[face]=first.depth;
        if(!ids.Resource(40u+face,first.depth)||!storage(first.depth,3u,512u,512u)||!cursor.Targets("frame",first))return false;
        for(auto i=0;i<casters;++i)if(!draw(rows[at++]))return false;
    }
    for(auto i=0u;i<6u*shadows;++i)if(!cursor.Barrier(8u,depths[i]))return false;
    if(!cursor.Targets("frame",rows[at],true,&h))return false;
    for(;at<rows.size();++at)if(!draw(rows[at]))return false;
    std::uint32_t work_a=0u,work_b=0u,color_root=0u,blur_root=0u,merge_root=0u,output_root=0u;
    auto post=h.spatial_resource;
    const auto family=p.OutputFamily();
    auto dispatch=[&](std::uint32_t root,std::string_view entry,std::uint32_t resource,std::uint32_t w,std::uint32_t height) {
        return cursor.Barrier(4u,resource)&&cursor.Dispatch("frame",family,entry,root,(w+7u)/8u,(height+7u)/8u,8u,8u);
    };
    if(!cursor.Root("frame",family,false,color_root,{{"scene","srv",0u,color},{"destination","uav",1u,work_a}})||
        !ids.Root(96u,color_root)||!dispatch(color_root,"RetainedSpatialColorCS",work_a,h.storage_width,h.storage_height))return false;
    auto source=work_a;
    for(auto i=0u;i<data.post.stages;++i) {
        auto& target=(i&1u)?work_a:work_b;
        if(!cursor.Root("frame",family,false,blur_root,{{"filtered","srv",1u,source},{"retained_spatial_post","srv",9u,post},
            {"destination","uav",1u,target}})||!ids.Root(97u,blur_root)||
            !dispatch(blur_root,"RetainedSpatialBlurCS",target,h.storage_width,h.storage_height))return false;
        source=target;
    }
    auto& target=source==work_a?work_b:work_a;
    if(!cursor.Root("frame",family,false,merge_root,{{"scene","srv",0u,color},{"filtered","srv",1u,source},
        {"destination","uav",1u,target}})||!ids.Root(98u,merge_root)||
        !dispatch(merge_root,"RetainedSpatialMergeCS",target,h.active_width,h.active_height)||
        !ids.Resource(23u,work_a)||!ids.Resource(24u,work_b)||
        !storage(work_a,1u,h.storage_width,h.storage_height)||!storage(work_b,1u,h.storage_width,h.storage_height)||
        p.resources.at(work_a)->name!="retained_spatial_a"||p.resources.at(work_b)->name!="retained_spatial_b"||
        !cursor.Root("frame",family,false,output_root,{{"time","cbv",0u,clock},{"color","srv",1u,target},{"output","uav",0u,output}})||
        !ids.Root(99u,output_root)||!dispatch(output_root,"RetainedSpatialOutputCS",output,h.present_width,h.present_height)||
        cursor.pos!=end||p.resources.at(2u)->size_bytes!=16ull*h.present_width*h.present_height)return false;
    const auto uint_value=[&](std::string_view name,auto expected){
        const auto found=std::find_if(package.parameters.begin(),package.parameters.end(),[&](const auto& r){return r.name==name;});
        return found!=package.parameters.end()&&found->type=="uint"&&found->value.size()==4u&&found->component_count==1u&&
            ReadU32(found->value.data())==expected;
    };
    if(!uint_value("nw05.present.width",h.present_width)||!uint_value("nw05.present.height",h.present_height))return false;
    if(std::none_of(frame.begin(),frame.end(),[](const auto& op){return op.opcode=="frame.select_cue";})&&
        !uint_value("nw06.timeline.duration_ticks",data.pose.duration))return false;
    return p.proof.resources.size()+3u==ids.resources.size()&&p.proof.roots.size()==ids.roots.size();
}
